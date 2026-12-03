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

Verify the failure, fix it, and add a regression test showing that the public fetch returns the expected observation from one request when worker creation is unavailable. Verify that the ordinary fetch still works. The implementation approach is open. This is not a general browser-support project or a fix for [Polars Parquet support](https://github.com/pola-rs/polars/issues/20876).

The tested implementation completes #1198; close it when the fix merges. Publishing this vision leaves the issue open.
