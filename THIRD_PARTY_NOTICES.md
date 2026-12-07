# Third-Party Notices & Attributions

MedSupply original application source code, documentation, and custom vector branding assets are licensed under the MIT License (see [LICENSE](./LICENSE)).
All third-party libraries, runtimes, icons, and bundled typography assets retain their respective original licenses and copyrights below. They are **not** relicensed under MedSupply's MIT license.

---

## Bundled Typography Assets (Self-Hosted WOFF2)

1. **Fraunces** (`frontend/src/assets/fonts/fraunces-latin-*.woff2`, distributed via `@fontsource/fraunces@5.3.1`)
   - **Original Author / Copyright**: Copyright 2020 The Fraunces Project Authors (`github.com/undercasetype/Fraunces`); `@fontsource` packaging by Google Inc. / Fontsource
   - **License**: SIL Open Font License, Version 1.1 (`OFL-1.1`)
   - **Notice Requirement**: Preserve copyright notice and full `SIL OPEN FONT LICENSE Version 1.1` text (`frontend/src/assets/fonts/OFL-FRAUNCES.txt`)
   - **Source URL**: `https://github.com/undercasetype/Fraunces` · `https://fontsource.org/fonts/fraunces`

2. **Instrument Sans** (`frontend/src/assets/fonts/instrument-sans-latin-*.woff2`, distributed via `@fontsource/instrument-sans@5.3.1`)
   - **Original Author / Copyright**: Copyright 2022 The Instrument Sans Project Authors (`https://github.com/Instrument/instrument-sans`); `@fontsource` packaging by Google Inc. / Fontsource
   - **License**: SIL Open Font License, Version 1.1 (`OFL-1.1`)
   - **Notice Requirement**: Preserve copyright notice and full `SIL OPEN FONT LICENSE Version 1.1` text (`frontend/src/assets/fonts/OFL-INSTRUMENT-SANS.txt`)
   - **Source URL**: `https://github.com/Instrument/instrument-sans` · `https://fontsource.org/fonts/instrument-sans`

---

## Original MedSupply Visual Assets

- **MedSupply Vector Mark, Wordmarks, App Icon, Favicon & Construction Sheet** (`frontend/public/favicon.svg`, `frontend/public/assets/brand/*.svg`, `docs/brand/medsupply-logo-construction.svg`, `frontend/src/components/brand/MedSupplyBrand.tsx`, `frontend/src/components/illustrations/LoginHeroIllustration.tsx`, `frontend/src/components/illustrations/EmptyIllustrations.tsx`): Original SVG artworks created for MedSupply. Note that the MIT software license grants copyright permissions for the files but does **not** grant trademark rights to the MedSupply name or brand marks.

---

## Backend Python Dependencies (Verified in `backend/.venv`)

| Package | Version | Original Author / Copyright | License | Attribution / Notice Requirement | Source URL |
|---|---|---|---|---|---|
| `fastapi` | `0.165.2` | Sebastián Ramírez | MIT | Include MIT copyright & permission notice | `https://github.com/fastapi/fastapi` |
| `pydantic` | `2.14.4` | Samuel Colvin & Pydantic Contributors | MIT | Include MIT copyright & permission notice | `https://github.com/pydantic/pydantic` |
| `SQLAlchemy` | `2.1.10` | Mike Bayer & Contributors | MIT | Include MIT copyright & permission notice | `https://www.sqlalchemy.org` |
| `argon2-cffi` | `25.1.0` | Hynek Schlawack | MIT | Include MIT copyright & permission notice | `https://argon2-cffi.readthedocs.io/` |
| `PyJWT` | `2.15.1` | José Padilla | MIT | Include MIT copyright & permission notice | `https://github.com/jpadilla/pyjwt` |
| `uvicorn` | `0.55.0` | Tom Christie & Encode Contributors | BSD-3-Clause | Retain BSD-3-Clause notice & no-endorsement clause | `https://github.com/Kludex/uvicorn` |
| `httpx` | `0.29.0` | Tom Christie & Encode Contributors | BSD-3-Clause | Retain BSD-3-Clause notice & no-endorsement clause | `https://www.python-httpx.org` |
| `numpy` | `2.5.5` | NumPy Developers (Travis E. Oliphant et al.) | BSD-3-Clause (with bundled 0BSD / MIT / Zlib / CC0-1.0 notices) | Retain BSD-3-Clause & bundled subcomponent notices | `https://numpy.org` |
| `pytest` | `9.2.0` | Holger Krekel, Brianna Laugher, Bruno Oliveira et al. | MIT | Include MIT copyright & permission notice | `https://docs.pytest.org/` |
| `hypothesis` | `6.170.29` | David R. MacIver & Zac Hatfield-Dodds | MPL-2.0 | Disclose modifications to MPL-covered files | `https://hypothesis.readthedocs.io` |
| `mypy` | `1.20.2` | Jukka Lehtosalo & Contributors | MIT | Include MIT copyright & permission notice | `https://www.mypy-lang.org/` |
| `ruff` | `0.17.6` | Astral Software Inc. | MIT | Include MIT copyright & permission notice | `https://docs.astral.sh/ruff` |

---

## Frontend JavaScript / TypeScript Dependencies (Verified in `frontend/node_modules`)

| Package | Version | Original Author / Copyright | License | Attribution / Notice Requirement | Source URL |
|---|---|---|---|---|---|
| `react` | `19.3.1` | Meta Platforms, Inc. & Affiliates | MIT | Include MIT copyright & permission notice | `https://react.dev/` |
| `react-dom` | `19.3.1` | Meta Platforms, Inc. & Affiliates | MIT | Include MIT copyright & permission notice | `https://react.dev/` |
| `react-router-dom` | `7.18.7` | Remix Software, Inc. | MIT | Include MIT copyright & permission notice | `https://github.com/remix-run/react-router` |
| `lucide-react` | `0.475.0` | Eric Fennis & Lucide Contributors | ISC | Include ISC copyright & permission notice | `https://lucide.dev` |
| `@fontsource/fraunces` | `5.3.1` | Fontsource / The Fraunces Project Authors | OFL-1.1 | Include SIL OFL 1.1 notice (`OFL-FRAUNCES.txt`) | `https://fontsource.org/fonts/fraunces` |
| `@fontsource/instrument-sans` | `5.3.1` | Fontsource / The Instrument Sans Project Authors | OFL-1.1 | Include SIL OFL 1.1 notice (`OFL-INSTRUMENT-SANS.txt`) | `https://fontsource.org/fonts/instrument-sans` |
| `@axe-core/playwright` | `4.14.1` | Deque Systems, Inc. | MPL-2.0 | Dev-only test dep; disclose edits to MPL files if modified | `https://github.com/dequelabs/axe-core-npm` |
| `@playwright/test` | `1.65.2` | Microsoft Corporation | Apache-2.0 | Dev-only test dep; preserve Apache-2.0 copyright & NOTICE | `https://playwright.dev` |
| `typescript` | `5.9.3` | Microsoft Corporation | Apache-2.0 | Dev-only build tool; preserve Apache-2.0 notice | `https://www.typescriptlang.org/` |
| `vite` | `6.4.6` | Evan You & Vite Contributors | MIT | Dev-only build tool; MIT notice | `https://vite.dev` |
| `vitest` | `3.2.7` | Anthony Fu & Vitest Contributors | MIT | Dev-only test runner; MIT notice | `https://github.com/vitest-dev/vitest` |
| `@testing-library/react` | `16.3.3` | Kent C. Dodds & Contributors | MIT | Dev-only test util; MIT notice | `https://github.com/testing-library/react-testing-library` |
| `@testing-library/jest-dom` | `6.9.1` | Ernesto Garcia & Contributors | MIT | Dev-only test util; MIT notice | `https://github.com/testing-library/jest-dom` |
| `eslint` | `9.39.5` | Nicholas C. Zakas & OpenJS Contributors | MIT | Dev-only linter; MIT notice | `https://eslint.org` |
| `eslint-plugin-jsx-a11y` | `6.10.2` | Ethan Cohen & Contributors | MIT | Dev-only linter plugin; MIT notice | `https://github.com/jsx-eslint/eslint-plugin-jsx-a11y` |
| `prettier` | `3.10.2` | James Long & Prettier Contributors | MIT | Dev-only formatter; MIT notice | `https://prettier.io` |
