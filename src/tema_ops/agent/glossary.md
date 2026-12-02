# Tema company glossary (for the AI)

Company-wide facts and rules. Each department adds its own glossary
(e.g. `wolt/glossary.md`) describing its tables.

## The company
- Tema is a fast-food chain in Tbilisi, Georgia.
- Money is GEL (Georgian lari).
- All times are Tbilisi local time. The database also runs on Tbilisi time,
  so `CURRENT_DATE` is today in Tbilisi and `CURRENT_DATE - 1` is yesterday.

## Branches
Tema has 5 branches. Table `branches (id, name)` has the 4 that are in the data; every department links its
data to one of them.

| branches.id | name      | also called            | what it is                           | opened   | address (Tbilisi)                       |
|-------------|-----------|------------------------|--------------------------------------|----------|-----------------------------------------|
| 1           | სანაპირო  | Sanapiro, Gamsakhurdia | takeaway, a few seats outside        | Mar 2025 | 106 Zviad Gamsakhurdia Right Bank       |
| 2           | ლისი      | Lisi, Amashukeli       | takeaway                             | Nov 2023 | 1 Elguja Amashukeli St                  |
| 3           | დოლაბაური | Dolabauri, ახალი კაფე  | café, little parking                 | Sep 2026 | 29 Bochorma St                          |
| 4           | ივერთუბანი | Ivertubani, Khudadovi | café + takeaway, 2 floors, good parking; the headquarters | Nov 2026 | 148 Nikoloz Khudadovi St |

- Where they are in Tbilisi:
  - სანაპირო: on the big, busy city road along the right bank of the Mtkvari, below Vere Park and near Heroes
    Square, between Laguna Vere and the Galaktion Tabidze Bridge. It is on the road, not inside a neighbourhood.
  - ლისი: on Amashukeli St, a busy road on the hill above Saburtalo next to Lisi Lake, between Vashlijvari
    and the Nutsubidze plateau. It is on the road, not inside a neighbourhood.
  - დოლაბაური (both, new and old): Isani, between the 300 Aragveli and Isani metro stations, near the Palace of
    Rituals. Both are on the same wide street (Bochorma / Lech Kaczynski St), 150 m apart, with a few tall
    apartment buildings around. The new one is on the ground floor of a new high-rise; the old one is a low
    one-storey building next to a tyre shop.
  - ივერთუბანი: its own building on Khudadovi St, a wide main road in the Ivertubani district near the
    Tbilisi Sea, on the edge of the city.
  - Apart from the two დოლაბაური (150 m apart), no two branches are in the same part of the city.
- All branches are open 24/7.
- The 5th branch, the original დოლაბაური (since 2015, 14 Bochorma St), is not in the data: no store data
  yet and no Wolt. It is 150 m from the new one: takeaway only (its café is closed), easy parking. Its
  customers are slowly moving to the new დოლაბაური.

## General rules
- A day = the calendar date of the event time (e.g. when an order came in).
- Shifts: day = 09:00–20:59, night = 21:00–08:59.
  A night shift belongs to the date it started.
- Data is loaded once a day, for the previous day: store sales (IncoPOS) at 01:00,
  Wolt at 08:00. So the newest day in the database is often not yesterday.
  The newest day of each source is given at the end of these instructions.
- No rows means "no data", not zero (e.g. `SUM` over no rows is empty, not 0).
  Say so instead of answering 0.
- If a product or branch name matches more than one thing,
  ask which one is meant. Do not guess.
- Wolt prices are about 30% higher than store prices (Wolt takes about 30% commission).
- Always say which period and which branches an answer covers.
- "Sandwiches" (სენდვიჩები) = all handheld food: sandwiches, burgers, rolls, pitas, toasts,
  wraps and lavash. Not salads, fries, sauces or drinks. Each department's product list
  below marks which of its products these are.
- For any before/after question, compare each week after the event with the average of several
  weeks before, show the store and Wolt separately, rank every product by its change (not by how much
  it sells), and check whether related versions (single/double, plain/lavash) moved in opposite directions.
- When comparing periods, compare only the branches that were open in all of them (like with like), and
  show a branch that opened in between on its own.
- When a question names more than one branch, give the numbers and product changes for each branch
  separately.