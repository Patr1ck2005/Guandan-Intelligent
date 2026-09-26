# DanLM competition bots — vendored, unmodified

These sources are **not ours**. They are vendored verbatim, for
non-commercial evaluation only, so that this project's Eval Lab can play
against opponents that were written by somebody else.

## Upstream

| | |
|---|---|
| Repository | https://github.com/dashidhy/DanLM |
| Branch / commit | `main` @ `16ace5ada4db39086bb4c8ebb372ed16cb82fab1` |
| Tree used | `baselines/` (all 70 `*.py` blobs; the `baselines/` prefix is stripped here, so `baselines/fin-caiji/caiji/` → `fin-caiji/caiji/`) |
| What they are | the 16 bots from the [1st National GuanDan AI Algorithm Competition](https://gameai.njupt.edu.cn/gameaicompetition/guandan_machine_code/index.html), which DanLM re-published after fixing them "one by one" |
| Fetched via | `https://api.github.com/repos/dashidhy/DanLM/git/trees/main?recursive=1` (layout) and `https://raw.githubusercontent.com/dashidhy/DanLM/main/<path>` (contents) |

Fetched file-by-file with `raw.githubusercontent.com`; the listed blob
sizes match the tree API (70 files, 1.17 MB of Python). No file was
edited, renamed or reformatted on the way in — the only additions in this
directory are this README, `LICENSE`, and the wrapper package that our
adapter imports them through (`guandan/ai/external/danlm_bot.py`).

## Licence — read this before using these bots

`LICENSE` in this directory is the upstream licence, fetched verbatim from
https://raw.githubusercontent.com/dashidhy/DanLM/main/LICENSE .

It is **Apache License 2.0 with an added non-commercial restriction**.
The additional terms are Section 10 of the upstream licence, quoted
verbatim:

> **10. Additional Terms — Non-Commercial Use Restriction.**
>
> Notwithstanding any other provision of this License, the following
> additional terms apply:
>
> (a) The Work and any Derivative Works may only be used for
>     non-commercial purposes. "Non-commercial purposes" include
>     academic research, personal use, educational use, and
>     evaluation purposes.
>
> (b) Any commercial use of the Work or Derivative Works —
>     including but not limited to incorporating the Work into a
>     commercial product or service, using the Work to generate
>     revenue, or using the Work in a commercial research setting —
>     requires prior written permission from the Licensor.
>
> (c) For commercial licensing inquiries, please contact the
>     copyright holder.

Practical consequences:

* Using these bots as **evaluation opponents** in this project (personal /
  research / evaluation) is inside the grant.
* Shipping them inside a commercial product, or using them in a
  commercial research setting, is **not** — it needs written permission
  from the DanLM authors.
* Apache-2.0's attribution/NOTICE obligations still apply on top of
  Section 10.

## What is deliberately NOT vendored

DanLM's own engine, encoder and evaluator ship **only** as macOS ARM64 +
CPython 3.12 `.so` files (`danzero/engine/*.cpython-312-darwin.so`,
`danzero/encoding/*.so`, `danzero/model/*.so`,
`danzero/eval/baseline_adapter.cpython-312-darwin.so`). There is no Python
source for them in the repository, so they cannot run on Windows/CPython
3.11 and are not vendored. The models (`ckpts/*.pt`, `*.onnx`) are also
not vendored.

That is exactly why the adapter in `guandan/ai/external/danlm_bot.py`
talks the *competition* protocol to the bot sources directly instead of
reusing DanLM's own harness.

## Layout

```
danlm_bots/
  1st-lalala/                2nd-egg-pancake/      2nd-flush-bomb/
  2nd-no-ai/                 3rd-chick-squad/      3rd-ez/
  3rd-hulalala/              fin-caiji/            fin-egg-expert/
  fin-go-go-go/              fin-guanglan-iot/     fin-honest-seu/
  fin-njupt-guandan-ai/      fin-xishang-tech/     part-369/
  part-youre-right/
```

Eight of the sixteen are wired up (see `BOT_PROFILES` in the adapter);
the others are vendored but carry an explicit, documented blocking reason
(torch dependency, a module missing upstream, a CWD file dependency, a
`rule_parse` entry point that needs the competition harness's
bookkeeping, or simply being a random baseline). Do not assume "present
here" means "runnable here".
