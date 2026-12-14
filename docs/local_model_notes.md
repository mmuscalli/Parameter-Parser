# Switching from Claude to a local model: pain points

A running record of what changed when the app's steps were answered by a locally hosted model (Ollama) instead of
the default Anthropic models, and what was done about it. It's meant as a checklist for trying other open models:
most of these will come up again with any model of similar size.

Setup so far: `qwen3.8:27b` on an RTX 3090 (24 GB), Ollama 0.40.16, served over the LAN; details in
`local_model_server_report.md`. Runs are kept in `runs/local_models/` (local only). The test runs and their
comparison with the references are one tool, `scripts/check_local_model.py` (see the checklist).

## Results so far

| Paper | Model | Context | Result | Time | Notes |
|---|---|---|---|---|---|
| eder1994 (prebiotic) | gemma3:12b (Mac, 24 GB) | 64K | 31 / 42 rows; yields mislabelled | 33 min | framework check only |
| eder1994 | qwen3.8:27b | 131072 | 42 / 42 rows, 87.2% of the reference | 5.3 min | two text columns empty (issue 1) |
| eder1994 | qwen3.8:27b, text field required | 131072 | 100% | 6.7 min | HPLC numbers as text (issue 2) |
| eder1994 | qwen3.8:27b, both fixes | 131072 | 100% (654 / 654), every analysis setting in its column | 4.5 min | |
| eder1994 | qwen3.8:27b, + `sample` required | 131072 | 100% | 6.9 min | chemistry output 6.2K -> 10.5K tokens |
| eder1994 | qwen3.8:27b, + `mode` / `meth` required | 131072 | 100% | 6.9 min | |
| teng2023 (exoplanets) | qwen3.8:27b | 131072 | 41 rows; 1,984 archive matches, 168 differ | 37 min | planet `sample` left out (issue 9) |
| teng2023 | qwen3.8:27b, + `sample` required | 131072 | 2,126 match, 21 differ, 0 missing | 34 min | modes as conflicts (issue 10) |
| teng2023 | qwen3.8:27b, + `mode` / `meth` required | 131072 | 2,130 match, 18 differ (all uncertainties), 0 missing | 34 min | |
| eder1994 | qwen3.8:27b, baseline with server timings (2026-11-11) | 131072 | 100% | 8.5 min | reading 179 s, writing 291 s |
| eder1994 | qwen3.8:27b, paper first (E1) | 131072 | 100% | 6.8 min | no reuse: reading 177 s (issue 14) |
| eder1994 | qwen3.8:27b, paper first + priming | 131072 | 99.8% (one calculated total) | 6.7 min | reading 107 s incl. priming |
| teng2023 | qwen3.8:27b, paper first + priming | 131072 | 2,115 match, 26 differ, 2 missing (all uncertainties) | 33.5 min | reading ~6.5 min (was ~15); writing ~25 min |
| eder1994 | qwen3.8:27b, priming, thinking off (E2) | 131072 | 99.5% (CaCl2 of set 001013: 3 cells) | 4.3 min | written 13.1K tokens (25.4K with thinking) |
| teng2023 | qwen3.8:27b, priming, thinking off (E2) | 131072 | 1,847 match, 19 differ, 270 missing (every stellar uncertainty) | 26.0 min | written 78.6K tokens (103K with thinking) |
| eder1994 | gpt-oss:20b (MoE, MXFP4), laptop M2 24 GB, images off, reasoning as the model decides (medium) | 40960 | none: stopped | 1 h 46 min | chemistry ran past the context twice (20.5K tokens out each); row plan a row per product (issue 17) |
| eder1994 | gpt-oss:20b, laptop, images off, reasoning low | 40960 | 25.7% (222 / 864 cells), 80 / 42 rows | 8.9 min | conditions, chemistry, kinetics answered empty (43-80 tokens); row plan by time point |
| eder1994 | gpt-oss:20b, laptop, images off, row plan and chemistry low, the rest medium, cap 20K | 131072 | 54.5% (471 / 864), 80 / 42 rows | 34.0 min | chemistry answered empty (46 tokens), kinetics none (none in the reference); conditions 13.7K, analysis 9.9K tokens |
| eder1994 | gpt-oss:20b, laptop, images off, row plan low, the rest (chemistry too) medium, cap 20K | 131072 | 30.2% (261 / 864), 80 / 42 rows | 68.2 min | chemistry: 20,000 (cap) then 8,776 tokens, no solutes; conditions quoted but left `text` empty this time (experiment / solution type, vessel, solvent, ... lost) |
| eder1994 | gpt-oss:20b, laptop, images off, row plan low, the rest medium | 131072 | none: stopped by hand | 1 h 46 min | row plan 3.0K tokens (4 min); conditions answered (13.7K tokens, 15 min); chemistry's first answer hit the 64,000-token cap after 84 min (issue 18) |

For comparison, Claude Standard (Sonnet) reproduces eder1994's values except wording, for about $0.26 (the reference
itself was made with it), and on teng2023 matches 2,132 archive values with 0 real differences and 27 not extracted,
for about $1.40–1.85. Archive counts are for the 36 rows the archive adopted, against the archive snapshot saved with
the Claude reference run (`scripts/check_local_model.py --paper teng2023`).

## Issues and what was done

### 1. Optional fields get left out

The compact answer formats leave rarely used fields optional, so Claude doesn't spend output tokens on them. Claude
always fills a field when it has something for it; qwen didn't. It named `experiment_type` and `solution_type`,
reasoned "= Batch" in its note, but left the text field (`txt`) out and sent `v = 0`. All 84 misses on eder1994 were
this.

- **Done:** requests to local servers make `txt` required in configurable steps' values (`local_models.LOCAL_REQUIRED`).
  Local runs are free, so the extra tokens don't matter. Claude's requests are unchanged.
- **Done:** a text value that arrives with no text is flagged, quoting the model's note, instead of being skipped.
- **Since then required too:** `sample` (issue 9), `mode` and `meth` (issue 10); see `local_models.LOCAL_REQUIRED`.
- **Still optional, watch for:** `b` basis, `ep` / `em` uncertainties, `lim`, `hi`. On teng2023 qwen filled
  uncertainties for 282 of 293 planet values, so these haven't caused losses yet.

### 2. Making a field required can change what the model writes into it

Requiring `txt` everywhere, including the analysis step's settings, made qwen write EVERY setting as text ("200",
"0.35") and drop the units, because that format doesn't say which settings are text. Six values went to the review.

- **Done:** the requirement applies only where each value is declared text or number (objects with `col`).
- **Done:** the analysis step reads a setting given as a bare number in the text as that number, in the setting's
  unit (noted).
- **Lesson:** a grammar forces a field to exist, not to be used correctly. Test a required-field change on a paper
  that exercises every step.

### 3. The context a server reports isn't the context that fits

Ollama's `/api/show` reports each model's architectural maximum (262,144 for both qwen3.8:27b and gemma4:31b). At that
size the KV cache doesn't fit in 24 GB, and layers move to the CPU: output fell from about 30 to 6.5 tokens/s.

- **Done (server side):** the usable context was measured (131072 / 81920) and is what's entered in the app.
- **Watch for:** the app's "Test connection" shows the reported maximum; enter the measured value, not that one.
  Other apps using the GPU take memory from the same budget.

### 4. Thinking models spend output on reasoning

qwen3.8 and gemma4 reason (about 1K tokens) before the JSON. It counts against the request's output limit and adds
time, but caused no failures so far.

- **Watch for:** steps with long answers near the context limit, where reasoning eats into the room left for the
  answer.

### 5. No prompt caching

With Claude the paper is sent once and read from the cache by every step. A local server reads the whole paper again
for every step: teng2023's six requests each carried 82–87K tokens (about 3–4 minutes of reading each on the 3090,
before any output). A whole paper took 34–37 minutes (eder1994: 4.5–7 minutes). The time scales with paper length
times the number of steps.

- **Done (E1, 2026-11-11):** requests to model servers start with the same opening -- a fixed system line, then the
  paper alone -- and the step's instructions, images and answer format come after; Ollama keeps the model loaded
  30 minutes (`keep_alive`); a paper queue on a server takes as many papers at once as the server takes requests.
  Plus priming (issue 14). Each step's audit now has the server's own `server_timing` (load, reading, writing,
  priming seconds), and `scripts/check_local_model.py` prints them.
- **Result:** reading time down 40% (eder1994) to ~55% (teng2023). Whole-paper time: eder1994 8.5 -> 6.7 min,
  teng2023 unchanged (33.5 min): writing ~100K tokens at ~70 tokens/s, one request at a time, is most of it.

### 6. One request at a time

Two parallel requests on one GPU each slowed to 6–8 tokens/s and took longer together than one after the other. The
app's "requests at once" stays at 1 for a single GPU, so parallel steps and passes wait their turn.

### 7. Less open-ended capture

qwen suggested no extra variables on eder1994 (the conditions step's `other` list was empty); Sonnet usually suggests
a few. Values outside the data pack's columns are therefore less likely to be offered for review with a local model.

### 8. Determinism

At temperature 0 qwen gave the same row plan on all three eder1994 runs (identical output token counts), so a re-run
after a fix shows the fix's effect rather than run-to-run variance. Claude varies more between runs.

### 9. The sample (row) of a value gets left out

The same as issue 1, with consequences far beyond one column. In the compact formats a value names its set (a planetary
system) and, optionally, its sample (a planet). qwen made one answer row per planet on teng2023 but left `sample` out
of every one, so every value counted for the whole system. The app keeps the first of two different values for one
place and flags the other, so each system's second planet got the first planet's numbers, and each joint-fit row the
RV fit's: 168 archive differences, 49 conflict flags.

- **Done:** `sample` is required for local servers wherever an answer names a set and a sample. Star-wide values still
  reached every planet of a system (the side effect to watch for, like issue 2); conflict flags fell to 0.
- **Cost:** answers name the sample on every row, so they get longer (eder1994 chemistry 6.2K -> 10.5K tokens).
- **Lesson:** the one-paper-one-row prebiotic test (eder1994) didn't show this, because its values per set are
  mostly the same for every row. A paper with several rows per set that differ (several planets, several solutions)
  is needed to catch it.

### 10. Posterior modes and other estimates come back as conflicts

Teng's Table 4 gives three inclinations for each joint fit (all, prograde, retrograde). Claude marks the second and
third with `mode`; qwen left `mode` out, so they read as conflicting values and the archive's prograde value went
unmatched.

- **Done:** `mode` and `meth` (estimates by another method) are required for local servers in configurable steps'
  values. Afterwards: 4 multimodal flags, 63 other-estimate flags, 0 conflicts.

### 11. Context: the answer shares the window with the paper

Every teng2023 request carried about 86K tokens of paper; the planet step then answered 30–38K tokens, about 120–125K
of the 131K context. A paper 5–10% longer, or a model that reasons longer, would be cut off or refused. The app checks
the prompt against the context before sending, and limits the answer to what's left.

- **Watch for:** long catalogue papers. Options: compact text (on for exoplanets), dropping the reference list, or
  a model / GPU that fits a larger context.

### 12. Dense tables: uncertainties misread

The last 18 teng2023 differences are all uncertainties (periastron time, eccentricity, log g errors) from dense
tables, e.g. 11.3 given as the periastron-time error of several planets. Values themselves all matched. Claude had
the same kind of misreading on this table before table pages were cut into pieces; qwen reads the same pieces less
precisely.

### 13. Model size

A 12B model (gemma3:12b) got the rows and conditions roughly right but mislabelled table values (yields read as
starting concentrations). About 27–31B is where the results became usable.

### 14. Hybrid models only go back to checkpoints (why the paper-first layout alone didn't help)

qwen3.8:27b is a hybrid model with recurrent layers (Ollama family "qwen35"). The server can't wind its memory back to
an arbitrary point, only to saved checkpoints, which sit near the end of each request. With the paper first, the next
step still couldn't return to "just after the paper" after a long step, and read the whole paper again (eder1994:
reading unchanged, 177 s). Plain requests showed Ollama itself reuses fine (18 s -> 1 s for a repeated opening).

- **Done:** before each step, inside the server's one-request slot, a priming request with only the opening (system
  line + paper, a 1-token answer) leaves a checkpoint right after the paper; the step then reads only its own part
  (conditions 35 -> 16 s, chemistry 42 -> 24 s, kinetics 32 -> 13 s). Priming again when the checkpoint is there
  takes 0.1-1.2 s. Only on private servers (on a hosted service it would be billed as a full read).
- **Side effect:** answers are no longer bit-for-bit identical between runs (resuming from a checkpoint is not the
  same arithmetic as reading from the start); issue 8's determinism is weaker now.
- **Watch for:** a model without recurrent layers wouldn't need the priming; it costs ~0.1 s a step there.

### 15. Thinking (E2)

Models > Connections has a "Thinking" setting per Ollama model (as the model decides / off -> `think: false`).
qwen3.8:27b on eder1994 with it off: 4.3 instead of 6.7 minutes, half the text written, but the CaCl2 of Table 2's
unlabelled block (set 001013) was missed -- the value that takes reasoning to place (99.5% instead of 99.8-100%).
teng2023 with it off: 26.0 instead of 33.5 minutes, but every stellar uncertainty was left out (270 values: st_mass,
st_rad, st_logg, st_met, st_lum err1/err2 on 27 rows) -- the optional `ep` / `em` fields, issue 1 again. **Keep
thinking on for qwen3.8:27b** (the default). Making ep / em required for local models would risk invented uncertainties
where a paper gives none; not done.

### 16. CPU spill is now detected (E3)

After a run's first request to each Ollama model the app asks /api/ps whether all of it is in GPU memory; if not, a
note and a flag name the share on the CPU and say to lower the context length. Checked live: qwen3.8:27b at 262,144 ->
69% on the GPU, flagged (31% on the CPU); at 131,072 -> 100%, no flag. The size estimate before sending now also
learns from what the server counted (only from full reads; it never shrinks).

### 17. gpt-oss: reasoning levels, not off (2026-12-10)

gpt-oss ignores `think: false` (a short test request: 4,000 tokens of reasoning and no answer, as with "high"); it
takes a level, `think: "low" / "medium" / "high"` (default medium). Models > Connections' Thinking column now offers
"Reasoning: low / medium / high" (Ollama's think level; `reasoning_effort` on OpenAI-compatible servers);
`check_local_model.py --reasoning LEVEL`. On the laptop (M2, 24 GB; 12.8 GB on the GPU at 40,960; ~15-17 tokens/s
written, ~190-210 read): at medium the row plan and chemistry ran past the context (28K, 20.5K tokens) and the run
stopped; at low it finished in 8.9 min but answered conditions, chemistry and kinetics with nothing ("No extractable
experimental conditions could be reliably identified") -- 25.7% of the reference's cells. Its low-reasoning row plan
was laid out right (sets by condition, rows by time point; 80 rows for 42, time points repeated). Not usable for the
extraction steps at either level on this paper.

### 18. Per-step reasoning and output caps; gpt-oss's context is cheap (2026-12-10)

gpt-oss uses sliding-window attention: on the laptop its memory hardly grows with the context (40,960 -> 12.8 GB,
131,072 -> 13.1 GB, all on the GPU), so the full 131K is the setting to use; the 40,960 of issue 17 was the cause of
"ran past the context", not the laptop. With 131K, the row plan on low and the other steps on medium: the row plan
took 4 min, experimental conditions answered with values at medium (13.7K tokens, empty at low), and chemistry's first
answer ran to the 64,000-token output cap after 84 minutes (a loop or endless reasoning; the text isn't kept), so the
run was stopped. Chemistry is the step that loses control at medium.

A model profile on a server now sets, per role and per extraction step (Models > Model profiles, the Reasoning and
Output cap columns and "Steps of their own"; `check_local_model.py --step-reasoning`, `--step-model`,
`--step-output-cap`): the reasoning, the model, and the longest answer (reasoning included). A step's own setting
wins over its role's; equations follow figure suggestions; the row plan and paper details don't take the extraction
steps' ('*') setting. The output cap stops a runaway answer early; the step is asked once more with twice the room
(as with the steps' own budgets). Nothing is sent unless set; Claude profiles don't show or send these.

Then (0.7.14-0.7.15): with chemistry on low and '*' capped at 20K, 34 min and 54.5% -- every step answered except
chemistry (46 tokens, nothing). With chemistry on medium too: its first answer hit the cap, the second wrote 8,776
tokens and still no solutes (30.2%, 68 min; experimental conditions, same settings, left its text values empty this
time -- runs on a server aren't repeatable even at temperature 0). gpt-oss:20b doesn't do this paper's chemistry step
at any level: the next try is another model for that step alone (`--step-model chemistry=...`).

From 0.7.15 an extraction step whose answer breaks off twice on a server is left out (flagged; its columns empty;
Resume asks for it again) instead of stopping the paper; paper details still stop it, and Claude runs are unchanged.

### 19. Chemistry on a laptop: one step tried on other models (2026-12-11)

`check_local_model.py MODEL --retry RUN_DIR --step STEP` asks one step of a finished local run again on another model
(its own `--context`, `--no-vision`, `--no-thinking` / `--reasoning`, `--cap`) and reuses the run's other answers (a
resume from a copy of the folder without that step's answer), then scores the result: minutes per try instead of a
whole run. `--model-context` / `--model-thinking` give a `--step-model` its own context and thinking in a full run.

qwen3:30b-a3b (MoE, 3B active, 18 GB Q4_K_M) on the laptop (GPU limit 17.8 GB): 8K context 92% on the GPU (175 / 23
tokens/s read / write), 16K 88% (156 / 21), 32K 82% (98 / 13.5), 65K 71% and swapping (26 / 2.8): 32K at most.
eder1994's chemistry prompt is ~21.8K tokens, so 32K leaves ~11K for the answer.

| chemistry on | written | result |
|---|---|---|
| gpt-oss:20b low / medium | 46 / 20,000 + 8,776 | nothing |
| qwen3:30b-a3b, thinking off, 32K | 35 | nothing (every list empty, in 3 s of writing) |
| qwen3:30b-a3b, thinking on, 32K | 12,648 + 11,059 | broke off twice (reasoning filled the room): left out |
| gemma3:12b (dense, images on), 32K | 3,474-4,585 | Table 1 read into 104-119 values in 11-13 min, but both peptide columns named 'Gly', row labels read as values, columns shifted: no reference cell gained |

The PDF's text layer loses the subscripts of '(Gly)2 / (Gly)3' ("(Gly), (Gly),"); gemma3 had the table images and
still named both 'Gly'. With 24 GB, no model tried does this paper's chemistry step; qwen3.8:27b (dense, 3090) does
(81 compounds). Next: the same retries on the PC for the smallest model that does.

On the PC (3090, 2026-12-13; `--url` / `--kind` send a retry to another server), the same base (gpt-oss:20b low,
54.5%). The other steps' misses (headspace gas, durations, temperatures, the plan's 80 rows) stay, so qwen3.8:27b's
83.4% is the most a chemistry answer can reach on it:

| chemistry on | context | time | written | result |
|---|---|---|---|---|
| qwen3.8:27b (control; images on) | 131K | 5.7 min | 19,046 | 83.4% |
| gemma3:27b (images on) | 32K | 3.6 min | 6,912 | 80.9%: peptide yields and salts read; a few rows' yields and salts missed |
| qwen3:14b, thinking off (text only) | 40K | 4.0 min | 9,424 | 66.4%: starting Gly and CuCl2 read, no product yield on any row |
| qwen3:14b, thinking on (text only) | 40K | 16.1 min | 20,000 + 19,251 | broke off twice: left out (54.5%) |

The smallest model that does the step is gemma3:27b (17 GB Q4, dense, images): more than the laptop's 17.8 GB GPU
limit, so not a laptop model. A 24 GB GPU can run every step locally with gemma3:27b or qwen3.8:27b on chemistry.

A smaller build on the laptop (2026-12-13): unsloth's Q3_K_M GGUF (`hf.co/unsloth/gemma-3-27b-it-GGUF:Q3_K_M`, 13.4 GB
+ image reader; Ollama's library has no gemma3:27b under Q4) is 16.0 GB at 32K, 84% on the GPU. Chemistry took 35.7
min (6,293 tokens written, flagged as spilling to the CPU) and scored 47.2%, below the base's 54.5%: 137 of its 144
compounds named 'Gly' (both peptides, as gemma3:12b did) and CuCl2 as 'CuCl'; the wrong 'Gly' values unsettle the
starting Gly and the set's independent variable. The 3-bit build loses what the 4-bit one reads. Next: the 4-bit
build (17 GB) with the GPU limit raised for one run.

The 4-bit build on the laptop with the GPU limit raised to 21.5 GB (`sudo sysctl iogpu.wired_limit_mb=21504`; Ollama's
server must be restarted to see it, and a menu-bar restart may not restart a server started by hand): at 32K Ollama
puts 60 of 63 layers on the GPU (88%); forcing all 63 (`num_gpu` 99) fails on the GPU ("Insufficient Memory",
empty answers) with 3% of memory free and 6 GB swapped. At 88%: chemistry 39.9 min (6,912 tokens written, as on the
3090), **81.5%** -- as good as the 3090's 80.9% (ceiling 83.4%), about 11x slower. So a 24 GB laptop can run
chemistry locally with gemma3:27b only with the limit raised, nothing else open, and ~40 min for this one step.

### 20. Runaway text at temperature 0; gemma3:27b on a whole paper (2026-12-13)

gemma3:27b on the 3090 (17.4 GB at 128K, all on the GPU: its sliding-window attention keeps the context cheap). Its
paper details answer looped in the `source` field: "title page / header, paper text, journal header, journal cover
page, journal spine, ... journal science robotics material, ..." -- 471,000 characters in 30 minutes, until the
output limit; the row plan (75 s of work) waited behind it, as the server answers one request at a time. At
temperature 0 the retry writes the same loop, so the step fails twice.

Paper details alone, gemma3:27b (`--retry RUN --step metadata --temperature T`):

| temperature | try 1 | try 2 |
|---|---|---|
| 0 | looped, looped again on the retry: run stops | - |
| 0.3 | looped, retry fine | fine (8 s) |
| 0.7 | looped, retry fine | fine (8 s) |
| 1.0 | fine | fine |

0.7.16: on a server, the paper details have a default output cap (`local_models.DEFAULT_OUTPUT_CAPS`, 4,096 tokens;
at most 878 written in 23 local runs, reasoning included; a profile's cap wins), so a loop costs ~2 minutes, not 30;
a retry at temperature 0 is sampled (`RETRY_TEMPERATURE` 0.7), so it is a new draw, not the same loop; and an answer
that breaks off is kept as `<step>.failed_output.txt` (it was only kept when malformed). First tries stay at 0.

The whole paper (eder1994, 128K, images on): the paper details looped once and the sampled retry finished. The
experimental conditions request then held the server for 900 s with no text at all (Ollama streams with a format: a
token every few hundredths of a second in a test; the gate sent nothing else; the next step started when the
connection closed) and the run stopped at the time limit. Asked again alone (`--retry`, which now asks a step with no
saved answer, `--timeout 3600`), it wrote 17,550 tokens in 8.9 min: **88.9%** of the reference (768 / 864 cells,
39 / 42 rows; misses: temperatures, a few sets' durations and yields). Steps on the server: row plan 74 s, chemistry
272 s, kinetics 142 s, analysis 61 s, experimental conditions 533 s: ~18 minutes one after another, against
qwen3.8:27b's 99.5% in 4.3 min. The 900 s stall is unexplained (seen once).

0.7.17: a server that sends nothing within its time limit (`errors.ServerTimeoutError`) is asked once more, like a
broken-off answer (the retry sampled too); a second time, an extraction step is left out and flagged ("the server
sent nothing within its time limit, twice"), the paper's other steps kept. The paper details still stop the run.

### 21. Optional value fields left out: analysis settings all 0 (2026-12-14)

qwen3.8:27b on Riggi2023 (three runs, temperature 0, the same answer each time) gave every analysis setting only
the required `par` / `q` / `src` / `c`, and left out `v`, `hi`, `u` and `txt`. Every value took its default 0:
Table 2's "Shots Per Set 1000" was written as laser-shots = 0, and the settings with units were dropped as
unvalued. On eder1994 (2026-11-10) the same model had filled them. Fix: all four are required for servers
(LOCAL_REQUIRED, `par` rules), and a whole-number setting with no value is never written as 0. In general,
whenever a step's answer has optional fields that carry the value, check a local run's raw answers for them: a
default that parses (0, '') is silent.
Checked live the same day (`scripts/check_local_model.py --retry RUN --step analysis`, the 3090, thinking off, 64 s):
every setting has its value. Analysis columns went from 3 to 19, with the voltages in kV, laser intensity 75:85 %,
laser shots 1000, shot sets 5 and spot volume 2 µL. Left for the model: ion polarity named `ionization`; the 40 °C
incubation no longer listed. (The retry also asked experimental_conditions again: the script runs without the
registry, so that step's `other` categories differ from the app run's and its request fingerprint didn't match.)

## Checklist for trying another model

1. Measure the context that fits on the GPU; don't use the reported maximum.
2. Run eder1994 first (short, every prebiotic step, a reference to score against):
   `python scripts/check_local_model.py MODEL --context N`. It prints each step's tokens and time, the share of the
   reference's cells reproduced and the most-missed columns. `--score RUN_DIR` compares a finished run again.
3. Look at empty columns in the scored misses: a column empty on every row usually means a skipped field (issue 1).
4. Look at the review items and analysis flags: numbers that arrived as text (issue 2).
5. Then teng2023 (`--paper teng2023`, ~35 min): several rows per set (issue 9), modes (issue 10), the context
   (issue 11) and uncertainties (12). The tool prints the archive matches; look at `conflicting_values` flags: many
   of them usually mean a field that places values (sample, mode, method) was left out.
6. Any new optional field added to an answer format is a candidate for `local_models.LOCAL_REQUIRED`.
