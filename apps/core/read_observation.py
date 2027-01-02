"""Bounded memo for one read-only observation, never a command/authority cache."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import wraps
from django.core.exceptions import ValidationError
from .read_budget import ReadLimit

_frame=ContextVar('psl_read_observation',default=None)
_read_only=ContextVar('psl_read_only_request',default=False)
MAX_FACTS=128  # Memory bound only; overflow computes normally and never blocks business work.


@contextmanager
def observation_scope():
    if _frame.get() is not None:
        yield;return
    token=_frame.set({})
    try:yield
    finally:_frame.reset(token)


@contextmanager
def read_only_request():
    """An API read: it shows records and runs no command."""
    token=_read_only.set(True)
    try:yield
    finally:_read_only.reset(token)


def is_read_only_request():
    return _read_only.get()


def is_observing():
    """True only while a single read-only observation is in progress."""
    return _frame.get() is not None


def read_observation(fn):
    @wraps(fn)
    def observe(*args,**kwargs):
        with observation_scope():return fn(*args,**kwargs)
    return observe


def observed_check(key, check):
    """Within one read-only observation, ask the same yes/no access question once.

    Commands cannot run inside an observation (assert_command_allowed), so a remembered answer is never used to
    authorise an effect; it lives only as long as this one read. A refusal is remembered as a refusal and raised again.
    """
    frame=_frame.get()
    if frame is None:return check()
    answers=frame.setdefault('__checks__',{})
    if key in answers:
        if answers[key] is not None:raise answers[key]
        return None
    try:check()
    except ReadLimit:raise  # one item's read budget, not an answer about the record
    except Exception as error:
        answers[key]=error;raise
    answers[key]=None
    return None


def observed_value(key, compute):
    """Within one read-only observation, compute the same policy lookup once (its value, or its refusal)."""
    frame=_frame.get()
    if frame is None:return compute()
    values=frame.setdefault('__values__',{})
    if key in values:
        ok,value=values[key]
        if ok:return value
        raise value
    try:value=compute()
    except ReadLimit:raise
    except Exception as error:
        values[key]=(False,error);raise
    values[key]=(True,value)
    return value


def assert_command_allowed():
    if _frame.get() is not None:raise ValidationError('Read-only observation cannot execute a domain command; start a fresh authorised command')


def observed_fact(fn):
    """Reuse a pure dossier fact only inside this observation; exceptions are never retained."""
    @wraps(fn)
    def read(d,*args,**kwargs):
        frame=_frame.get()
        if frame is None:return fn(d,*args,**kwargs)
        try:parameters=json.dumps([args,kwargs],sort_keys=True,separators=(',',':'),allow_nan=False)
        except (ValueError,TypeError):return fn(d,*args,**kwargs)
        key=(fn.__module__,fn.__qualname__,d._meta.label_lower,d._state.db,d.case_id,d.pk,parameters)
        if key in frame:
            value=frame[key];return deepcopy(value) if isinstance(value,(dict,list,tuple)) else value
        value=fn(d,*args,**kwargs)
        if len(frame)<MAX_FACTS:frame[key]=deepcopy(value) if isinstance(value,(dict,list,tuple)) else value
        return value
    return read
