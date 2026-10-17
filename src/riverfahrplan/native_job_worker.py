"""A process-owned native worker reused only after a clean river-job boundary."""
from contextlib import contextmanager
import os

from .worker_session import RustWorkerSession


RETAINED_COUNTERS = (
    'retained_values', 'retained_json_bytes', 'retained_datasets',
    'retained_dataset_estimated_bytes', 'retained_regional_indices',
    'retained_regional_index_estimated_bytes',
)


class NativeJobWorker:
    def __init__(self, argv, cache_limit_bytes):
        self.argv = list(argv)
        self.cache_limit_bytes = cache_limit_bytes
        self.owner = os.getpid()
        self.session = None
        self.generation = 0
        self.jobs = 0

    def close(self):
        session, self.session = self.session, None
        if session is not None:
            session.close()

    @contextmanager
    def job(self):
        if os.getpid() != self.owner:
            raise ValueError('native job worker cannot be reused after fork')
        if self.session is not None and self.session.process.poll() is not None:
            self.close()
        if self.session is None:
            self.session = RustWorkerSession(self.argv, cache_limit_bytes=self.cache_limit_bytes)
            self.generation += 1
            self.jobs = 0
        session = self.session
        self.jobs += 1
        info = {'process_pid': self.owner, 'worker_pid': session.process.pid,
                'generation': self.generation, 'job_in_generation': self.jobs,
                'reused': self.jobs > 1, 'reusable_after_job': False,
                'retained_after_job': None}
        try:
            yield session, info
            # A failed river may already have retired the worker. No subsequent
            # cleanup request should replace its original error message.
            if self.session is session:
                session.drop('river')
                stats = session.stats()
                if (type(stats) is not dict or any(type(stats.get(k)) is not int or stats[k] != 0
                                                  for k in RETAINED_COUNTERS)):
                    raise ValueError('native river job left retained state; worker retired')
                info['retained_after_job'] = {k: stats[k] for k in RETAINED_COUNTERS}
                info['reusable_after_job'] = True
        except BaseException:
            self.close()
            raise
