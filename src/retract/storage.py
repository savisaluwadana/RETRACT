"""Relate is the sole persistent store; commands run on its owning thread."""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Callable, TypeVar

T = TypeVar("T")

class TransactionWorker:
    def __init__(self, path: str):
        import relate
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._lock = Lock()
        self._closed = False
        try:
            self._connection = self._executor.submit(relate.connect, path).result()
        except BaseException:
            self._executor.shutdown()
            raise

    def run(self, command: Callable[..., T]) -> T:
        with self._lock:
            if self._closed:
                raise RuntimeError("worker is closed")
            future = self._executor.submit(self._transaction, command)
        return future.result()

    def _transaction(self, command):
        conn = self._connection
        conn.autocommit = False
        try:
            result = command(conn)
            conn.commit()
            return result
        except BaseException:
            conn.rollback()
            raise

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            future = self._executor.submit(self._connection.close)
        try:
            future.result()
        finally:
            self._executor.shutdown()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

def rows(conn, query, **params):
    return conn.execute(query, params).fetchall()

def write(conn, query, **params):
    conn.execute(query, params).consume()
