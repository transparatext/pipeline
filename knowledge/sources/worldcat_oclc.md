# WorldCat (OCLC APIs)

_Last verified: 2026-12-10 · code: none yet · decisions: — · reports: —_

**What it holds:** WorldCat, the union catalogue of OCLC member libraries worldwide: bibliographic records, which
libraries hold an item, and links to online copies.

**Access (read 2026-12-10 on developer.api.oclc.org and oclc.org/developer; the developer site is a JavaScript
app, rendered in Playwright; its OpenAPI files are at `/docs/<api>/…/openapi-external-prod.yaml`):**
- **WorldCat Discovery API v2** (`https://discovery.api.oclc.org/worldcat-org-ci/…`): search (brief, summary and
  detailed bibs, `openAccess=true` filter), other editions of a record, and member holdings for a known item.
  Package: WorldCat Discovery Premium. "Who Can Use It: Libraries that maintain a WorldCat Discovery Premium
  subscription; Libraries that maintain a WorldShare Management Services (WMS) subscription." Sandbox: no.
- **Access Options API** (same server, `/access-options/open-access-links?oclcNumber=…`): open-access links per
  OCLC number, with `contentSource` one of `hathiTrust`, `archiveOrg`, `projectGutenberg`, `other`. This is exactly
  "where is a digitized copy". Same package, same eligibility, sandbox: no.
- **WorldCat Search API v2** (`/wcv2`): search records, holdings, retention commitments. "Who can use it: Libraries
  that maintain a OCLC Cataloging and Metadata subscription (full cataloging) and a FirstSearch/WorldCat Discovery
  subscription. Both are required." Has its own terms and conditions. Sandbox: yes (test data only, as far as the
  page says nothing else). Search API 1.0 ended 31 December 2024.
- **Auth:** OAuth2 client credentials (`https://oauth.oclc.org/token`) with a WSKey and secret. "Requests for
  Production WSKeys must go through a validation process to verify the requestor's standing in relation to either
  their organization or the data they want to access, or both." Keys are requested in OCLC's Service Configuration,
  which a library's staff log in to. **An individual cannot get a production key alone: it goes through a
  subscribing library.**

**Limits and etiquette:** not read yet (the terms pages need the key-request login or were not fetched).

**Reachable from:** the cloud for the docs (developer.api.oclc.org, www.oclc.org allowed 2026-12-10). The API host
`discovery.api.oclc.org` and `oauth.oclc.org` are not on the allowlist; a production run would be a laptop script.

**What we measured:** nothing yet.

**Open ideas:** ask Yale Library (draft in `knowledge/outreach.md`) whether Yale has WorldCat Discovery Premium (for
Discovery + Access Options) or full cataloging + FirstSearch/Discovery (for Search API v2), and whether a researcher
may use a key under it. With a key: search our titles without a copy, take OCLC numbers, ask Access Options for
HathiTrust / archive.org links. Unknown: how well WorldCat covers 17th–19th-century German prints beyond what
K10plus, DDB and the libraries' own catalogues already gave us.
