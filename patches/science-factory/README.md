# Patch for science-factory: match records by name through `records.yaml`

A prototype, written against `open-science-pillars/science-factory@516635b`.
It has not been proposed there.

## The problem

The factory allows one unblinding of a subject and window. It decides whether
two subjects are the same by comparing their text, after folding case and
spacing. So `global-surface-temperature` and `global surface temperature` are
two subjects, and a second study of the same record is not seen. Product names
are compared the same way: `GISTEMP v4` and `GISS Surface Temperature Analysis`
do not match.

## The change

An optional file, `records.yaml`, beside `unblindings.jsonl`:

```yaml
records:
  - id: gistemp
    names: ["GISS Surface Temperature Analysis", "GISTEMP v4"]
```

Before comparing, the tools read each name as the record it names.

| Where | What changes with the file present |
|---|---|
| `sf.py` registration and unblinding (`earlier_unblindings`) | A second study of the same record under another name is exploratory. |
| `sf.py` status listing | Marks such lines `SAME SUBJECT`, and says which subject values the file does not hold. |
| `explore.py` start and hand-over checks | An exploratory study cannot hold out, or explore, what another name of the record already covers. |
| `held_out.py` already-analysed check | Two names of one product are `same`, so the overlap is refused instead of passing. |

Lookup ignores case, spacing and punctuation between words. A name with a
version also matches by its family. What is written to the record is unchanged,
so lines written before the file existed still match.

With no file, behaviour is unchanged. A file that cannot be read, or that gives
one name to two records, is refused; it is never treated as absent.

## Apply and test

```bash
cd science-factory
git apply /path/to/0001-records-yaml.patch
uv run tools/held_out.py selftest
uv run tools/sf.py selftest
uv run tools/explore.py selftest
uv run tools/check_factory.py
uv run tools/check_factory.py --selftest
```

The patch applies cleanly to `516635b` and to the later head `9b0cecf`. On
`9b0cecf`, every suite was run on an unpatched and a patched copy:

| Suite | Unpatched | Patched |
|---|---|---|
| `held_out.py selftest` | 68 of 68 | 73 of 73 (5 new) |
| `sf.py selftest` | 830 of 830 | 833 of 833 (3 new) |
| `explore.py selftest` | 429 of 429 | 429 of 429 |
| `check_factory.py` | VALID | VALID |
| `check_factory.py --selftest` | 145 of 145 | 145 of 145 |

## Not done

- **Names that change their meaning.** The file says "this name is this record",
  with no dates. A name that pointed at one product in one release and another
  in the next (the `GCAG` column of `datasets/global-temp`) must be left out,
  or the tools will treat two products as one.
- **Subjects with different keys.** `{record: X}` and `{record: X, source: Y}`
  are still two subjects.
- **Regions.** Still compared by name.
- **Who may change the file.** Matching is done when the tools run, so removing
  a name later would hide an earlier match. The file should change only by a
  person's pull request, and the registration should bind its checksum. Neither
  is enforced here.
- **Noisy notes.** The status listing names every subject value the file does
  not hold, including values that are not records (`monthly-mean-anomaly`).
- **Documentation.** `docs/` and the skills do not mention the file yet.
- **`explore.py`** has no new self-test of its own; its changed lines are
  covered only by the existing 429 passing.
