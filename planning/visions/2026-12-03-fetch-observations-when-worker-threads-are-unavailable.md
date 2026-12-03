# Fetch observations when worker threads are unavailable

A notebook user should be able to fetch an observation with `rr.fetch_by_provider` when the request can run on the calling thread but the runtime cannot start a worker. Diagnose and fix the failure reported in [RivRetrieve #1198](https://github.com/RivRetrieve/RivRetrieve/issues/1198). The reporter saw it in JupyterLite with xeus-python and reported that running requests one at a time worked for Hub’Eau and FOEN.

## Reproducing the failure

At `0fbfe5d1`, select one Hub’Eau daily mean and fetch one day:

```python
import rivretrieve as rr

selection = rr.find(provider="fr_hubeau", station="1011000101", quantity="discharge",
                    frequency="P1D", statistic="mean")
result = rr.fetch_by_provider(selection, start="2025-01-03", end="2025-01-03")
```

The local reproduction used a fixed HTTP 200 JSON response for `obs_elab`: `{"data":[{"code_station":"1011000101","grandeur_hydro_elab":"QmnJ","date_obs_elab":"2025-01-03","resultat_obs_elab":12000}],"next":null}`. Run the same fetch in separate processes with that response:

- With threads available: one request, one `discharge_daily_mean` observation of **12 m³/s**.
- Make `threading.Thread.start` raise `RuntimeError("can't start new thread")` during the fetch: the call raises before it sends any request. `fetch_by_provider` visits providers one at a time, but the shared scheduler in `src/rivretrieve/_internal/execution.py` submits work to a pool even for this single request.
- As a diagnostic control, executing the scheduled work on the calling thread with thread creation still blocked returned the same row from one request. This is evidence, not a prescribed fix.

Separately, in the [JupyterLite xeus demo](https://jupyterlite.github.io/xeus-lite-demo/lab/index.html) with XPython 3.13.1, constructing a one-worker pool succeeded; submitting the first task raised the reported error. The demo lacked RivRetrieve and Polars, so this was not an end-to-end browser fetch.

## Done when

Verify the failure, fix it, and add a regression test showing that the public fetch returns the expected observation from one request when worker creation is unavailable. The one-request example is a minimal reproduction, not a special case: a fetch that needs several requests should also work when each can run on the calling thread. Verify that the ordinary fetch still works. The implementation approach is open. This is not a general browser-support project or a fix for [Polars Parquet support](https://github.com/pola-rs/polars/issues/20876).

The tested implementation completes #1198; close it when the fix merges. Publishing this vision leaves the issue open.

## Reproduction evidence

Save the script as `repro1198.py` and run the three commands from the repository root at the reproduction revision. The script checks the **pre-fix** behavior: `blocked` exits successfully only if it reproduces the failure. Machine-specific path prefixes in the local output are omitted.

<details>
<summary>Runnable local reproduction (repro1198.py)</summary>

```python
"""Run each of healthy, blocked, serial in a fresh process with uv run --frozen python."""
import argparse
import json
import os
import sys
import tempfile
import threading
import traceback
from concurrent.futures import Future
from contextlib import ExitStack
from unittest.mock import patch

import rivretrieve as rr
from rivretrieve._internal import execution, transport

mode = argparse.ArgumentParser(description=__doc__)
mode.add_argument('mode', choices=['healthy', 'blocked', 'serial'])
mode = mode.parse_args().mode
station = '1011000101'
product = 'discharge_daily_mean'
url = 'https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab'
day = '2025-01-03'
body = json.dumps({'data': [{'code_station': station, 'grandeur_hydro_elab': 'QmnJ',
                           'date_obs_elab': day, 'resultat_obs_elab': 12000}], 'next': None}).encode()
calls = []
attempts = []


def answer(session, request, timeout_seconds):
    assert request.url == url
    assert request.params['code_entite'] == station and request.params['grandeur_hydro_elab'] == 'QmnJ'
    calls.append(threading.current_thread().name)
    print('controlled HTTP:', request.method.value, request.url, dict(request.params), 'on', calls[-1])
    return transport.SenderResponse(body, 200, 'application/json')


def refuse_start(thread):
    attempts.append(thread.name)
    raise RuntimeError("can't start new thread")


class InlineExecutor:
    def __init__(self, **kwargs):
        pass

    def submit(self, fn, *args):
        future = Future()
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)
        return future

    def shutdown(self, **kwargs):
        pass


with tempfile.TemporaryDirectory() as cache, ExitStack() as scopes:
    scopes.enter_context(patch.dict(os.environ, {'RIVRETRIEVE_CACHE_DIR': cache}))
    selection = rr.find(provider='fr_hubeau', station=station, quantity='discharge', frequency='P1D', statistic='mean')
    scopes.enter_context(patch.object(transport, '_send_with_session', answer))
    if mode != 'healthy':
        scopes.enter_context(patch.object(threading.Thread, 'start', refuse_start))
    if mode == 'serial':
        scopes.enter_context(patch.object(execution, 'ThreadPoolExecutor', InlineExecutor))
    try:
        results = rr.fetch_by_provider(selection, start=day, end=day, cache='bypass', on_issue='raise')
    except RuntimeError as exc:
        if mode != 'blocked' or str(exc) != "can't start new thread":
            raise
        traceback.print_exc(file=sys.stdout)
        assert len(attempts) == 1 and attempts[0].startswith('rivretrieve-sched') and not calls
        print('reproduced:', attempts, 'controlled HTTP calls:', len(calls))
    else:
        assert mode != 'blocked' and set(results) == {'fr_hubeau'}
        rows = results['fr_hubeau'].data.select('station_id', 'product_id', 'value', 'unit').rows()
        print(mode, 'rows:', rows, 'controlled HTTP calls:', len(calls))
        assert rows == [(station, product, 12.0, 'm3/s')] and len(calls) == 1
        assert calls == ['MainThread'] if mode == 'serial' else calls[0].startswith('rivretrieve-sched')
        assert not attempts
```

</details>

<details>
<summary>Commands and captured results</summary>

```text
$ uv run --frozen python repro1198.py healthy
controlled HTTP: GET https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab {'code_entite': '1011000101', 'date_debut_obs_elab': '2025-01-01', 'date_fin_obs_elab': '2025-01-05', 'grandeur_hydro_elab': 'QmnJ', 'size': 2500} on rivretrieve-sched_0
healthy rows: [('1011000101', 'discharge_daily_mean', 12.0, 'm3/s')] controlled HTTP calls: 1
exit 0
```

```text
$ uv run --frozen python repro1198.py blocked
Traceback (most recent call last):
  File "repro1198.py", line 67, in <module>
    results = rr.fetch_by_provider(selection, start=day, end=day, cache='bypass', on_issue='raise')
  File "src/rivretrieve/_internal/discovery.py", line 1517, in fetch_by_provider
    result = _fetch_provider_series(
        provider_id,
    ...<15 lines>...
        account_keys=account_keys_by_provider.get(provider_id),
    )
  File "src/rivretrieve/_internal/discovery.py", line 1997, in _fetch_provider_series
    raw_result = handle.observations(
        stations=stations,
    ...<18 lines>...
        cancel_event=cancel_event,
    )
  File "src/rivretrieve/_internal/registry.py", line 226, in observations
    result = self._drive_engine(
        request,
    ...<16 lines>...
        cancel_event=cancel_event,
    )
  File "src/rivretrieve/_internal/registry.py", line 312, in _drive_engine
    assembled = drive(
        engine_request,
    ...<28 lines>...
        cancel_event=cancel_event,
    )
  File "src/rivretrieve/_internal/driver.py", line 3019, in drive
    acquisition_result = execute_planned_acquisition(
        provider.request_planner,
    ...<10 lines>...
        cancel_event=cancel_event,
    )
  File "src/rivretrieve/_internal/request_planning.py", line 1392, in execute_planned_acquisition
    for task_outcome in obs_scheduler.iter_completed(obs_tasks):
                        ~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "src/rivretrieve/_internal/execution.py", line 241, in iter_completed
    fut = executor.submit(self._execute_task, task, grant, policy)
  File "<uv-python>/cpython-3.13.14-macos-aarch64-none/lib/python3.13/concurrent/futures/thread.py", line 180, in submit
    self._adjust_thread_count()
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^
  File "<uv-python>/cpython-3.13.14-macos-aarch64-none/lib/python3.13/concurrent/futures/thread.py", line 203, in _adjust_thread_count
    t.start()
    ~~~~~~~^^
  File "repro1198.py", line 39, in refuse_start
    raise RuntimeError("can't start new thread")
RuntimeError: can't start new thread
reproduced: ['rivretrieve-sched_0'] controlled HTTP calls: 0
exit 0
```

```text
$ uv run --frozen python repro1198.py serial
controlled HTTP: GET https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab {'code_entite': '1011000101', 'date_debut_obs_elab': '2025-01-01', 'date_fin_obs_elab': '2025-01-05', 'grandeur_hydro_elab': 'QmnJ', 'size': 2500} on MainThread
serial rows: [('1011000101', 'discharge_daily_mean', 12.0, 'm3/s')] controlled HTTP calls: 1
exit 0
```

</details>

<details>
<summary>Browser notebook cells, output, and traceback</summary>

```text
#1198: reproduced thread-start failure in a browser, not the full fetch.
Runtime: https://jupyterlite.github.io/xeus-lite-demo/lab/index.html?exposeAppInBrowser=true
Chrome/158.0.8127.107 (headless); fresh temporary profile removed. JupyterLite 0.7.0; Python 3.13 (XPython) notebook. Cells run via Shift+Enter. Rendered output follows.

Cell 1:
import sys, importlib.util, traceback
from concurrent.futures import ThreadPoolExecutor
print(sys.version, sys.platform)
print({n:bool(importlib.util.find_spec(n)) for n in ('rivretrieve','polars','pip','micropip','pyarrow')})
try:
    import rivretrieve as rr
except ImportError as e:
    print(repr(e))
with ThreadPoolExecutor(max_workers=1) as pool:
    print('constructed pool')
    try:
        print(pool.submit(lambda: 42).result())
    except Exception:
        traceback.print_exc()
print('inline:', (lambda: 42)())

3.13.1 (main, Apr 30 2025, 11:41:46) [Clang 20.0.0git (https:/github.com/llvm/llvm-project 1d810ece2b2c8fab7772049386 emscripten
{'rivretrieve': False, 'polars': False, 'pip': True, 'micropip': False, 'pyarrow': False}
ModuleNotFoundError("No module named 'rivretrieve'")
constructed pool
Traceback (most recent call last):
  File "/tmp/xpython_42/1924021376.py", line 12, in <module>
    print(pool.submit(lambda: 42).result())
          ~~~~~~~~~~~^^^^^^^^^^^^
  File "/lib/python3.13/concurrent/futures/thread.py", line 180, in submit
    self._adjust_thread_count()
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^
  File "/lib/python3.13/concurrent/futures/thread.py", line 203, in _adjust_thread_count
    t.start()
    ~~~~~~~^^
  File "/lib/python3.13/threading.py", line 973, in start
    _start_joinable_thread(self._bootstrap, handle=self._handle,
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
                           daemon=self.daemon)
                           ^^^^^^^^^^^^^^^^^^^
RuntimeError: can't start new thread
inline: 42

Cell 2:
from pip._internal.cli.main import main
print('pip exit:', main(['install', '--only-binary=:all:', '--retries', '0', '--timeout', '5', '--disable-pip-version-check', 'rivretrieve']))

---------------------------------------------------------------------------
ModuleNotFoundError                       Traceback (most recent call last)
Cell In[2], line 1
----> 1 from pip._internal.cli.main import main
      2 print('pip exit:', main(['install', '--only-binary=:all:', '--retries', '0', '--timeout', '5', '--disable-pip-version-check', 'rivretrieve']))

File /lib/python3.13/site-packages/pip/_internal/cli/main.py:11
      8 import sys
      9 import warnings
---> 11 from pip._internal.cli.autocompletion import autocomplete
     12 from pip._internal.cli.main_parser import parse_command
     13 from pip._internal.commands import create_command

File /lib/python3.13/site-packages/pip/_internal/cli/autocompletion.py:12
      9 from itertools import chain
     10 from typing import Any
---> 12 from pip._internal.cli.main_parser import create_main_parser
     13 from pip._internal.commands import commands_dict, create_command
     14 from pip._internal.metadata import get_default_environment

File /lib/python3.13/site-packages/pip/_internal/cli/main_parser.py:9
      6 import subprocess
      7 import sys
----> 9 from pip._internal.build_env import get_runnable_pip
     10 from pip._internal.cli import cmdoptions
     11 from pip._internal.cli.parser import ConfigOptionParser, UpdatingDefaultsHelpFormatter

File /lib/python3.13/site-packages/pip/_internal/build_env.py:16
     13 from types import TracebackType
     14 from typing import TYPE_CHECKING, Protocol, TypedDict
---> 16 from pip._vendor.packaging.version import Version
     18 from pip import __file__ as pip_location
     19 from pip._internal.cli.spinners import open_spinner

ModuleNotFoundError: No module named 'pip._vendor'

Pool construction succeeded; the first submit failed before returning a Future. Inline execution returned 42. Stock demo lacked RivRetrieve and Polars and pip CLI failed before installing anything. rr.fetch_by_provider, provider HTTP calls and parquet were not tested. No project edits or publication.
```

</details>
