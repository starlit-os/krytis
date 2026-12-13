"""Offline regression tests for the Bow toolchain gate."""

import importlib
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from uuid import uuid4
from threading import Event
from unittest.mock import MagicMock, Mock, patch

import grpc

bow = importlib.import_module("bow-artifact-check")
re = bow.re_pb2


class Failure(grpc.RpcError):
    def __init__(self, status):
        super().__init__(status)
        self.status = status

    def code(self):
        return self.status

    def details(self):
        return "failed"


class BowTests(unittest.TestCase):
    def setUp(self):
        self.fetch = Mock()
        self.cas = Mock()
        for target, name, result in (
            (bow, "channel", MagicMock()),
            (bow.remote_asset_pb2_grpc, "FetchStub", self.fetch),
            (bow.re_grpc, "ContentAddressableStorageStub", self.cas),
        ):
            self.enterContext(patch.object(target, name, return_value=result))

    def verify(self, elements, expected):
        data = "".join(f"{e}.bst\tk\n" for e in elements)
        with patch.object(sys, "stdin", io.StringIO(data)), redirect_stdout(io.StringIO()) as out, \
                patch.object(sys, "argv", ["check", "idx", "store", __file__]), \
                patch.dict(os.environ, BOW_TOKEN=uuid4().hex):
            self.assertEqual(bow.main(), expected)
        return out.getvalue().splitlines()

    def test_order_and_rpc_cutoff(self):
        later = Event()

        def check(fetch, cas, name):
            self.assertIs(fetch, self.fetch)
            self.assertIs(cas, self.cas)
            if name == "krytis/a/k":
                self.assertTrue(later.wait(3))
                return "missing", "not in index"
            if name == "krytis/b/k":
                later.set()
                raise Failure(grpc.StatusCode.UNAVAILABLE)
            return "ok", "0 blobs in storage"

        with patch.object(bow, "check", check):
            self.assertEqual(self.verify("abc", 2), [
                "missing\ta.bst\tnot in index", "error\tb.bst\tUNAVAILABLE: failed"])

    def test_index_and_stale_storage(self):
        response = bow.remote_asset_pb2.FetchBlobResponse()
        self.fetch.FetchBlob.return_value = response
        response.status.code = bow.code_pb2.NOT_FOUND
        self.assertEqual(self.verify("a", 1), ["missing\ta.bst\tnot in index"])
        response.status.code = bow.code_pb2.INTERNAL
        self.assertEqual(len(self.verify("ab", 2)), 2)
        response.status.code = bow.code_pb2.OK
        read = re.BatchReadBlobsResponse()
        read.responses.add().status.code = bow.code_pb2.NOT_FOUND
        self.cas.BatchReadBlobs.return_value = read
        self.assertEqual(self.verify("a", 1), [
            "missing\ta.bst\tin index, but storage lacks the Artifact proto"])

    def test_tree_and_metadata(self):
        self.fetch.FetchBlob.return_value = bow.remote_asset_pb2.FetchBlobResponse()
        artifact = bow.artifact_pb2.Artifact()
        artifact.files.hash = "root"
        artifact.low_diversity_meta.hash = "low"
        artifact.high_diversity_meta.hash = "high"
        artifact.public_data.hash = "public"
        artifact.logs.add().digest.hash = "log"
        root = re.Directory()
        root.directories.add().digest.hash = "child"
        child = re.Directory()
        child.files.add().digest.hash = "file"
        reads = []
        for proto in (artifact, root, child):
            read = re.BatchReadBlobsResponse()
            read.responses.add(data=proto.SerializeToString())
            reads.append(read)
        self.cas.BatchReadBlobs.side_effect = reads
        missing = re.FindMissingBlobsResponse()
        missing.missing_blob_digests.add(hash="file")
        self.cas.FindMissingBlobs.return_value = missing
        self.assertEqual(self.verify("a", 1), ["missing\ta.bst\tin index, but storage lacks 1 of 5 blobs"])
        request = self.cas.FindMissingBlobs.call_args.args[0]
        self.assertEqual([d.hash for d in request.blob_digests], ["low", "high", "public", "log", "file"])
        self.cas.BatchReadBlobs.side_effect = reads
        reads[-1].responses[0].status.code = bow.code_pb2.NOT_FOUND
        self.assertIn("lacks 1 directories", self.verify("a", 1)[0])

    def test_probe_errors(self):
        pending = self.cas.FindMissingBlobs.future.return_value
        for index, storage, endpoint in [(False, True, "store"), (True, False, "idx"), (True, True, "idx")]:
            self.fetch.FetchBlob.side_effect = Failure(grpc.StatusCode.UNAUTHENTICATED) if index else None
            pending.result.side_effect = Failure(grpc.StatusCode.PERMISSION_DENIED) if storage else None
            rc, reason = bow.probe("idx", "store", b"", "test")
            self.assertEqual(rc, 2)
            self.assertTrue(reason.startswith(endpoint + ":"))
        self.assertEqual(pending.cancel.call_count, 2)

    @patch.object(bow.time, "sleep")
    def test_retry(self, sleep):
        storage = self.cas.FindMissingBlobs.future
        self.fetch.FetchBlob.side_effect = [Failure(grpc.StatusCode.NOT_FOUND), None]
        storage.return_value.result.side_effect = [Failure(grpc.StatusCode.DEADLINE_EXCEEDED), None]
        self.assertEqual(bow.probe("idx", "store", b"", "test")[0], 0)
        self.assertEqual([c.args[0] for c in bow.channel.call_args_list], ["idx", "store"] * 2)
        sleep.assert_called_once_with(bow.PROBE_WAIT)
        for rpc in (storage, self.fetch.FetchBlob):
            self.assertEqual([c.kwargs["timeout"] for c in rpc.call_args_list], [20, 20])

    @patch.object(bow.time, "sleep")
    def test_both_down_exhaust_index_retries(self, sleep):
        storage = self.cas.FindMissingBlobs.future
        storage.return_value.result.side_effect = Failure(grpc.StatusCode.PERMISSION_DENIED)

        def unavailable(*args, **kwargs):
            self.assertEqual(storage.call_count, self.fetch.FetchBlob.call_count)
            raise Failure(grpc.StatusCode.UNAVAILABLE)

        self.fetch.FetchBlob.side_effect = unavailable
        self.assertEqual(bow.probe("idx", "store", b"", "test"), (2, "idx: UNAVAILABLE: failed"))
        self.assertEqual(storage.return_value.cancel.call_count, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_rpc_failure_cancels_blocked_read(self):
        started = Event()
        closed = Event()
        cancelled = Event()
        bow.channel.return_value.__exit__.side_effect = lambda *_: closed.set()

        def check(fetch, cas, name):
            if name == "krytis/a/k":
                self.assertTrue(started.wait(3))
                raise Failure(grpc.StatusCode.UNAVAILABLE)
            started.set()
            if closed.wait(3):
                cancelled.set()
            return "ok", "0 blobs in storage"

        with patch.object(bow, "check", check):
            self.assertEqual(self.verify("ab", 2), ["error\ta.bst\tUNAVAILABLE: failed"])
        self.assertTrue(cancelled.is_set())


if __name__ == "__main__":
    unittest.main()
