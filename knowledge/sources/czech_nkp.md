# Czech National Library (NKP) and the Czech digital libraries

_Last verified: 2026-12-08_

**What it holds:** Google Books names NKP as the owner of some scans of MK translations we miss (6 owner ids in the
pilot, `NKP:<10 digits>`).

**Access tried (2026-12-08, from the cloud):**
- Kramerius 5 at NKP: `https://kramerius5.nkp.cz/search/api/v5.0/search` (Solr, JSON, no key). Free text returns
  single pages; `fq=fedora.model:monograph` restricts to books. **Only ≈ 1,100 monographs dated 1750–1830** (371 with
  `language:ger`): too few to be where Google's NKP scans are.
- Kramerius 7 at `kramerius.nkp.cz/search/api/client/v7.0/…`: 404.
- Czech Digital Library aggregate `api.ceskadigitalniknihovna.cz/search/api/client/v7.0/search`: answers, field
  names not yet worked out (0 hits for Klopstock's Messias; edismax gave 400).

**Open ideas:** find where NKP's Google scans are catalogued (NKP's own catalogue; the Manuscriptorium /
"Google books NKP" project); low priority: 6 of ~50 owner ids.
