"""Interrupt only the local process belonging to the current listing job."""
import subprocess
import time
from contextvars import ContextVar

checkpoint=ContextVar('listing_checkpoint',default=None)


class Interrupted(Exception):
    pass


def run(args, *, timeout, capture_output=True, input=None, **kwargs):
    check=checkpoint.get()
    if not check:
        return subprocess.run(args,input=input,capture_output=capture_output,timeout=timeout,**kwargs)
    check()
    deadline=time.monotonic()+timeout
    with subprocess.Popen(args,stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kwargs) as proc:
        try:
            while True:
                try:
                    out,err=proc.communicate(input=input,timeout=0.8)
                    check()
                    return subprocess.CompletedProcess(args,proc.returncode,out,err)
                except subprocess.TimeoutExpired:
                    if time.monotonic()>=deadline:
                        raise
                    input=None
                    check()
        except BaseException:
            proc.kill()
            proc.communicate()
            raise
