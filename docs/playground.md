[Docs](README.md) / [Search methods](project-guide/05-decisions.md)

# Interactive demos

Use **Flavor Lab** to see why a distance changes. Use **Orbit** to see
where text vectors come from. Both use temporary data. They run separately
from the [authenticated service](api-demo.md) and leave its records alone.

After [setup](README.md#set-up-once), start both demos from the repository
root with `make demo`. Keep the terminal open. Press Ctrl+C there when done.

## Try Flavor Lab

Open [Flavor Lab](http://127.0.0.1:8787).
No SQL service, sign-in, model download or API key is required. Each dish
has four sample ratings from 0 to 10. The photos are generated illustrations.
Slate Vec DB searches the ratings for heat, sweetness, tang and crunch.

Read the four positions as `[heat, sweetness, tang, crunch]`. A point
in this four-dimensional space is just a dish with four ratings.

1. Start with `[7, 4, 3, 8]`. The nearest dish is Korean fried chicken.
   Select **See the math** to check the distance of √2.
   The dish has `[8, 5, 3, 8]`. Only heat and sweetness differ. The
   straight-line gap is √(1² + 1² + 0² + 0²).
2. Lower Crunch from 8 to 2. Chili ramen moves to first place.
   Click any menu result to compare it with your preferences.
3. Try `[4, 4, 3, 8]`. Manhattan picks Korean fried chicken because it
   adds the gaps directly. Euclidean picks the double cheeseburger.
   The menu uses an exact scan. Change the scoring rule above the menu to
   compare straight-line distance (Euclidean), proportions (cosine) or
   weighted intensity (dot product). The last two display higher-is-better
   scores. Dishes with equal scores share the same rank.
4. Return to Euclidean distance. Open **Compare searches** and select **Try a harder example**. Compare
   the top five exact and HNSW results, then widen the graph search.
   The overlap counts matching IDs. When different choices tie for fifth,
   the demo labels them as equally good after checking their exact scores.
   The larger dataset uses 100 seeded variations per dish. The comparison
   uses a small graph with M=4, construction ef=40 and search ef=5 or 50.
   Each timing is the median of nine warm searches on the temporary index.
   These measurements apply only to this sample.
5. Select **IVF-Flat** and change **Clusters to check**. Compare the number
   of recipes inspected with the number of top-five matches. Select **Product
   quantization** and try rechecking 40 candidates. The size bars compare
   vector bytes with codes and codebooks. They exclude row IDs and the graph.
6. Close the comparison. Switch to **Weighted Euclidean** to give each
   flavor its own importance. For Hamming or Jaccard, move a rating from
   four to five to see the corresponding bit turn on.

### Read the two comparisons

| Control | What stays the same | What changes |
| --- | --- | --- |
| **Compare scores** | The menu and your preferences | The definition of a good match |
| **Compare searches** | The query and scoring rule | Which candidates the search considers |

If four of the five exact IDs also appear in an approximate result,
the ID overlap is 4/5, or 80% recall@5. A tie at fifth place can change
the ID without making the score worse. The [six-row experiment](project-guide/05-decisions.md)
shows a genuine miss.

## Try Orbit

Open the [text demo](http://127.0.0.1:8787/orbit.html) from the same server.
Try **hot lava**, switch from Exact to HNSW, or tap a planet to search by
example. **Add or edit** changes the current tab until you refresh it.

The offline encoder uses TF-IDF. Words that occur in fewer descriptions
carry more weight. Try `hot lava`, then change the query to `hot`. Look at
how the shared words affect the ranking. Each search encodes the names,
groups, descriptions and query together. The demo builds a fresh temporary
cosine index and measures the search separately from that setup. See
[the actual numbers](project-guide/04-tech-stack.md#build-a-tiny-text-search).

### Optional embedding providers

To enable a second option in the source menu, set environment variables
for the local server before starting it. Keep keys out of browser code and Git.

- `ORBIT_API_KEY` enables OpenAI text-embedding-3-small.
- `ORBIT_PROXY_PORT`, `ORBIT_PROXY_MODEL` and optionally `ORBIT_PROXY_KEY`
  enable an embeddings-compatible local CLI proxy. It must accept batched
  `POST /v1/embeddings` over HTTP on 127.0.0.1. Chat-only proxies won't work.

Only selecting a provider sends text to it. Each search sends all descriptions
and the query. A proxy can forward them upstream. Provider costs may apply.
Run this demo on a trusted computer only. Keep it bound to loopback.
