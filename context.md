\# Vinted jeans listing: context from the chat of 20–21 December 2026



\## The business

\- Sells men's jeans (and some ladies' jeans) on eBay, about 3,200 pairs, and is gradually moving them onto Vinted.

\- Vinted shop: \*\*sarahughff\*\* (a registered Vinted Pro business), profile `https://www.vinted.co.uk/member/69028568`.

\- Stock data comes from an eBay/Sixbit spreadsheet with one row per pair. Each pair has a 5-character \*\*Vinted code\*\* (e.g. `41CDA`, `0E994`). It must always be treated as text, because Excel turns `0E994` into 0.

\- Every Vinted title ends with ` #CODE`. As of 20 Dec, \*\*all live listings have a code\*\* (the last 6 without one were fixed: #DF851, #15948, #12943, #AF510, #880E3, #39396).

\- Photos are named like `P6046968.JPG`. The highest-numbered photo of each pair is the main (full front) shot.



\## How listing works (the "vinted-jeans-listing" skill)

1\. Check the profile so nothing is listed twice.

2\. A Python script turns each spreadsheet row into a title, description, category, brand, size, condition, colour and price. Vinted price = eBay price − 1.99.

3\. A JavaScript form filler fills the "Sell an item" form (`/items/new`) in one tab per pair. It reads everything back, and a tab is only ready when it says `ALL OK`.

4\. The user adds the photos herself, checks the parcel size still says \*\*Medium\*\*, then presses Upload.

5\. Claude checks the profile for the new listings and keeps a code-and-URL spreadsheet.



\*\*Preferences:\*\*

\- Batches of \*\*10\*\*, never more than 10 tabs open, reusing tabs that have gone back to the profile.

\- Fill the whole batch first, then the user uploads. No refilling while she uploads: she chose batches over rolling refills, because overlapping activity is easier for Vinted to spot.

\- Each pair's photo line goes in the hand-over, ready to paste into the photo picker's File name box, main photo first:

&#x20; `"P6046968.JPG" "P6046962.JPG" "P6046963.JPG" ...`

\- Before the first batch, ask about every query in the sheet at once: measurements that don't add up (inside leg + rise far from outside leg), typos, odd conditions.

\- Rules:

&#x20; - "Brand New With Tags" → Vinted condition "New with tags".

&#x20; - Keep BNWT and suffixes like XP in capitals.

&#x20; - Material is Denim only.

&#x20; - Parcel is always Medium.

\- She is aware that automating Vinted is against their terms. Stop if Vinted shows any warning. No fake pauses or tricks to disguise the automation.



\## What was done on 20 December

\- Listed all 40 pairs from `claude\_vinted\_test.xlsx` in batches of 10 (codes 9314D … C6689).

\- One listing (A8366) was deleted by the user because it had the wrong photos, then refilled and relisted.

\- Files produced:

&#x20; - `Vinted links.xlsx`: all 40 codes and live URLs, in sheet order.

&#x20; - `Photo names all 40.xlsx`: photo lines for all 40 pairs.

&#x20; - `Vinted date listed.xlsx`: the date listed for all 795 live listings.

\- Reconciliation: the user's 795 URLs matched the profile exactly (893 items in total: 795 for sale and 98 sold). Vinted's own count briefly showed 790, then caught up.

\- The skill update was drafted and shown for review. It covers the profile check, up-front queries, the BNWT and XP rules, typo fixes, photo lines in the hand-over, the batch preferences and a loader that adds to the saved data instead of replacing it.



\## Technical findings (useful for the user's own app)

\*\*Reading the profile\*\*

\- Titles are no longer in the photo `alt` text. Each item has a \*\*`title` attribute\*\* with the full title, brand, condition, size and price. The item ID is in `data-testid="product-item-id-<ID>"`.

\- Scrolling 800+ items takes a few minutes. Run it as a background loop and poll, because one script call times out after about 45 s.

\- Faster and exact: `/api/v2/wardrobe/69028568/items?page=N\&per\_page=96\&order=newest\_first`, about 10 pages, a few seconds apart, from a logged-in tab. Each item has `id`, `title`, `is\_closed` (sold), `is\_reserved`, `is\_hidden`, `is\_draft`, `price` and `photos`.

\- \*\*Date listed\*\* = the main photo's `high\_resolution.timestamp` (Unix time). This changes if the main photo is replaced later.



\*\*Filling the form: stable ways to find each field (these don't break when Vinted restyles)\*\*

\- Plain IDs: `title`, `description`, `price`, `category`, `brand`, `size`, `condition`, `color`, `material`. Parcel radios use IDs starting `package\_type\_selector\_`; Medium is `package\_type\_selector\_2`.

\- Dropdowns: the button has `aria-expanded` and `aria-controls`, which points to the ID of the options list. Options are `\[role=radio]` or `\[role=checkbox]` with the option name in `aria-label`. Pick options by visible name, never by position.

\- To set a text field, set its value and fire `input` and `change` events. Typing key by key drops letters on Vinted.

\- Close a dropdown by clicking its own button again, not by pressing Escape.

\- Avoid styling classes such as `web\_ui\_\_…` or hashed ones. They change often.



\## The user's own app

\- A Python desktop app (written by Claude in another chat) that fills the Vinted form with Selenium / ChromeDriver.

\- Problem: it finds fields by CSS classes, which keep changing.

\- Suggested fixes:

&#x20; 1. Switch to the IDs and ARIA lookups listed above, keeping all the selectors in one settings file.

&#x20; 2. Give each field fallbacks (ID → accessibility name → visible label), and log whenever a fallback was needed.

&#x20; 3. Read every field back after filling, and stop loudly if anything doesn't match. When a field can't be found, save the page's HTML.

&#x20; 4. Add a \*\*daily health check\*\* that opens `/items/new` without submitting, confirms every field is found, and compares the form's structure with yesterday's. It warns on any change, and Claude can suggest a code fix for the user to approve.

\- Next step: attach the app's .py file(s) so the changes can be made.



\## Still open

\- On 21 Dec the user had \*\*825\*\* in her records against \*\*826\*\* on Vinted. Plan: she pastes all her URLs, and Claude finds the extra listing or any code that's listed twice.

\- Optional: build a full record (code, URL, date listed, live or sold) from the profile and check it against the eBay sales or stock list, to catch pairs sold on eBay that are still live on Vinted.

\- Going forward, the user will keep a record of everything listed on Vinted.

