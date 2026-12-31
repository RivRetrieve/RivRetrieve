# Documentation and docstring guidelines

Apply these guidelines to documentation in `docs/` and to public API docstrings.

## Audience

Write for an educated reader in hydrology with basic Python knowledge. Assume familiarity
with established hydrological terms. Do not assume software-engineering expertise or
knowledge of RivRetrieve internals. Explain unfamiliar terms where they first matter.

## Prose and anti-AI-prose rules

- Keep a factual, explanatory voice. Start with substance; omit section-announcing
  filler, decorative transitions, promotional language, inflated claims, and forced
  friendliness.
- Do not use em dashes. Use a sentence break, comma, parentheses, or explicit connecting
  word instead.
- Do not use rhetorical contrastive negation (such as `not merely X, but Y`). State the
  point directly; keep factual negatives only for real limitations or likely
  misunderstandings.
- Use consistent names for the same concept instead of rotating technical synonyms,
  unpack dense noun clusters, and prefer concrete verbs (`compare` rather than
  `perform a comparison`).

## Substance and examples

- Describe current behavior and practical consequences for users. Leave internal
  verification methods, receipt internals, and catalogue-counting procedures in
  maintainer records unless the page is specifically about those methods.
- Preserve units, qualifications, source terminology, unknowns, and the distinction
  between null values, absent rows, and failed requests. Keep historical evidence
  explicitly historical.
- Give readable code examples with exact API names, accurate output in comments, and
  blank lines separating logical steps and output comment blocks.

## Before and after

State what the reader needs to understand or do rather than how maintainers verified it.

**Availability in practical terms:**
- Before: "Positive catalogue evidence does not establish continuous records or values in
  a particular requested period."
- After: "A station being listed does not guarantee that it has data for every quantity
  or requested period."

**Conversions instead of internal unit codes:**
- Before: "HydroPortail's discharge unit code is `l`, which its unit dictionary defines
  as l/s; it does not mean a volume in litres here."
- After: "RivRetrieve converts discharge from litres per second to cubic metres per
  second, and stage from millimetres to metres."

**Practical consequence of a network distinction:**
- Before: "The packaged catalogue contains 869 temperature stations and 6,454 hydrometric
  stations, with no shared station identifiers."
- After: "Temperature comes from a separate monitoring network. Do not assume that a
  station selected for discharge also provides temperature."

## Public API docstrings

- Use NumPy-style docstrings (rendered by `mkdocstrings`) for public functions and
  user-facing returned types, methods, and attributes, including `_internal` code.
- Omit redundant summaries or sections when the name and signature already explain the
  interface. Document non-obvious constraints, units, return contents, side effects,
  and failure behavior, and add examples when they clarify use.
- Follow the prose rules above and keep docstrings accurate when interfaces change.

## Page metadata

- New user-facing pages in `docs/` (outside `docs/providers/`) should include a
  double-quoted YAML frontmatter `description` (concise, factual, around 120 to
  160 characters, no em dashes).
- Provider guides under `docs/providers/<provider>.md` get their
  `<meta name="description">` automatically from their `#` heading and opening
  summary table via `docs/hooks.py`; add explicit frontmatter `description` only
  when an override is needed.
- `docs/providers/index.md` and `docs/index.md` are populated from `README.md`
  during the MkDocs build. Keep provider agency names linked to
  `https://rivretrieve.github.io/providers/<provider>/` in the `README.md` table.
