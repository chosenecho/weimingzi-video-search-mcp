"""Read-only retrieval for polished manuscripts."""
import heapq
import re
from math import log, sqrt
from collections import Counter, defaultdict
from datetime import date

from build_index import grams
from vocabulary import RELATED, TOPICS, VARIANTS

CONTEXT_CHARS = 1200


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Expected integer in {low}..{high}")
    return value


def closest(text, terms):
    hits = []
    for term in terms:
        pos = text.find(term)
        while pos >= 0:
            hits.append((pos, term))
            pos = text.find(term, pos + 1)
    hits.sort()
    counts = Counter()
    left = 0
    best = (len(text)+1, 0)
    for end, term in hits:
        counts[term] += 1
        while len(counts) == len(terms):
            start, word = hits[left]
            best = min(best, (end-start, start))
            counts[word] -= 1
            if not counts[word]:
                del counts[word]
            left += 1
    return best


def excerpt(text, pos, span, words, size=140):
    """Keep a verbatim window around the closest group of matching terms."""
    if len(text) <= size:
        return text
    # Case folding can expand a character, e.g. ß becomes ss.
    if len(text.casefold()) != len(text):
        offset = 0
        for i, char in enumerate(text):
            offset += len(char.casefold())
            if offset > pos:
                pos = i
                break
    padding = max(0, (size - span - max(map(len, words))) // 2)
    start = min(max(0, pos - padding), len(text) - size)
    return text[start:start + size]


def match_info(hit, terms, size=140):
    n, found, text, pos, span = hit
    snippet = excerpt(text, pos, span, found, max(size, max(map(len, found))))
    return dict(paragraph=n, keywords=[terms[t] for t in terms if t in found],
                text=snippet, truncated=len(snippet) < len(text))


def title_clue(db, video, terms, best, group):
    """Look for missing details in the same transcript, without scoring the title."""
    title = video["title"].casefold()
    pairs = {t: set(re.findall(r"(?=([一-鿿]{2}))", t)) for t in terms}
    if not any((len(t) >= 2 and t in title) or any(p in title for p in ps)
               for t, ps in pairs.items()):
        return None
    covered = set().union(*(h[1] for h in best))
    shown = title + "\n" + "\n".join(h[2].casefold() for h in best)
    missing_groups = defaultdict(set)
    for t, ps in pairs.items():
        if group[t] not in {group[w] for w in covered}:
            missing_groups[group[t]].update(p for p in ps if p not in shown)
    missing = list(missing_groups.values())
    clues = set().union(*missing)
    if len(clues) < 2:
        return None
    winner = None
    score = (0, 0, 0, 0)
    for n, text in db.execute("SELECT paragraph,text FROM passages WHERE video_id=?",
                              (video["video_id"],)):
        folded = text.casefold()
        found = {p for p in clues if p in folded}
        if len(found) < 2:
            continue
        span, pos = closest(folded, found)
        rank = (sum(bool(ps & found) for ps in missing), len(found), -span, -n)
        if rank > score and span <= 138:
            score = rank
            winner = dict(paragraph=n, text=excerpt(text, pos, span, found))
    return winner


def keyword_groups(keywords, synonyms=None):
    """Keep independent anchors intact, including when optional aliases overlap."""
    if synonyms is not None and not isinstance(synonyms, dict):
        raise ValueError("synonyms 应为关键词到近义词的映射")
    aliases = {}
    for key, values in (synonyms or {}).items():
        if isinstance(values, str):
            values = [values]
        if not isinstance(key, str) or not isinstance(values, list) or not all(
            isinstance(v, str) for v in values
        ):
            raise ValueError("近义词请用字符串或字符串数组")
        aliases[key.strip().casefold()] = values
    anchors = {w.strip().casefold() for k in keywords for w in k.split("|")}
    terms, group = {}, {}
    for item in keywords:
        words = [w.strip() for w in item.split("|")][:3]
        if not all(words):
            raise ValueError("请提供非空关键词")
        for value in aliases.get(words[0].casefold(), []):
            if len(words) >= 3:
                break
            word = value.strip()
            key = word.casefold()
            if 0 < len(word) <= 64 and "|" not in word and key not in anchors and key not in group:
                if key not in {w.casefold() for w in words}:
                    words.append(word)
        # Explicit alternatives get the first slots. Merge aliases even when
        # the client supplied both spellings as separate keywords.
        for word in VARIANTS.get(words[0].casefold(), ()):
            if len(words) < 3 and word not in {w.casefold() for w in words}:
                words.append(word)
        keys = [w.casefold() for w in words]
        shared = {group[k] for k in keys if k in group}
        label = min(shared) if shared else len(terms)
        if len(shared) > 1:
            for k in group:
                if group[k] in shared:
                    group[k] = label
        terms.update(zip(keys, words))
        group.update(dict.fromkeys(keys, label))
    return terms, group


def search_videos(db, keywords, date_from=None, date_to=None, limit=5, video_id=None, offset=0,
                  synonyms=None):
    integer(limit, 1, 10)
    integer(offset, 0, 10**7)
    if video_id is not None and offset:
        raise ValueError("offset 仅用于全库翻页，视频内搜索请省略")
    if not isinstance(keywords, list) or not 1 <= len(keywords) <= 8 or any(
        not isinstance(k, str) or not 1 <= len(k.strip()) <= 64 for k in keywords
    ):
        raise ValueError("请提供 1 至 8 个关键词，每个 1 至 64 字符")
    terms, group = keyword_groups(keywords, synonyms)
    def groups(words):
        return {group[t] for t in words}
    count = len(groups(terms))
    for value in (date_from, date_to):
        if value is not None and (not isinstance(value, str) or date.fromisoformat(value).isoformat() != value):
            raise ValueError("日期格式应为 YYYY-MM-DD")
    if date_from and date_to and date_from > date_to:
        raise ValueError("起始日期晚于结束日期")
    query = " OR ".join("(" + " AND ".join(grams(t).split()) + ")" for t in terms)
    source = "pairs JOIN passages p ON p.rowid=pairs.rowid"
    condition = "pairs MATCH ?"
    args = [query]
    if video_id is not None:
        if not isinstance(video_id, str) or not video_id.strip():
            raise ValueError("请提供候选中的完整 video_id")
        # Use the (video_id, paragraph) index, including for single-character terms.
        source, condition, args = "passages p", "p.video_id = ?", [video_id]
    elif any(len(t) == 1 for t in terms):
        # Single characters have no bigram. Scan only for these uncommon requests.
        source, condition, args = "passages p", "1", []
    rows = db.execute(f"""SELECT p.video_id, paragraph, text FROM {source}
        JOIN videos v USING(video_id)
        WHERE {condition} AND (? IS NULL OR date>=?) AND (? IS NULL OR date<=?)""",
        (*args, date_from, date_from, date_to, date_to))
    grouped = defaultdict(list)
    frequency = Counter()
    for vid, n, text in rows:
        folded = text.casefold()
        found = [t for t in terms if t in folded]
        if not found:
            continue
        span, pos = closest(folded, found) if len(found)>1 else (0, folded.index(found[0]))
        frequency.update(groups(found))
        grouped[vid].append((n, frozenset(found), text, pos, span))

    if video_id is not None:
        hits = grouped.get(video_id, [])
        if not hits:
            return dict(total=0, results=[], total_paragraphs=0)
        # One exact term is enough inside a known video. Prefer full coverage,
        # then rare terms, nearby occurrences and earlier paragraphs.
        def paragraph_rank(hit):
            n, words, _, _, span = hit
            return (-len(groups(words)), sum(frequency[g] for g in groups(words)), span, n)

        video = dict(db.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone())
        video["matched_keywords"] = [terms[t] for t in terms if any(t in h[1] for h in hits)]
        video["matches"] = [match_info(h, terms) for h in heapq.nsmallest(limit, hits, key=paragraph_rank)]
        return dict(total=1, results=[video], total_paragraphs=len(hits))

    # Dampen IDF so one unusual term cannot easily swamp a complete match.
    total = db.execute("SELECT count(*) FROM passages").fetchone()[0]
    weights = {t: sqrt(1 + log((total + 1) / (frequency[t] + 1))) for t in groups(terms)}

    def weight(words):
        return sum(weights[g] for g in sorted(groups(words)))

    related = {w for t in terms for w in RELATED.get(t, ())} - terms.keys()
    topics = {w for t in terms for w in TOPICS.get(t, ())} - terms.keys()
    candidates = []
    for vid, hits in grouped.items():
        seen = frozenset().union(*(h[1] for h in hits))
        if count > 1 and len(groups(seen)) < 2:
            continue
        hits.sort(key=lambda h: h[0])
        best, local = (), ()
        previous = None
        for hit in hits:
            n, words, text, pos, span = hit
            # Compare full single paragraphs with discounted two-paragraph windows.
            score = (weight(words), len(groups(words)), -span, -n)
            if score > local:
                local, best = score, (hit,)
            if previous and previous[0] + 1 == n:
                union = previous[1] | words
                if len(groups(union)) > max(len(groups(previous[1])), len(groups(words))):
                    distance = len(previous[2]) - previous[3] + pos
                    score = (0.85 * weight(union), len(groups(union)), -distance, -n)
                    if score > local:
                        local, best = score, (previous, hit)
            previous = hit
        # Only the winning passage can break a tie, not a distant excerpt.
        passage = " ".join(h[2] for h in best).casefold() if related or topics else ""
        hints = (any(w in passage for w in related), any(w in passage for w in topics))
        if len(best) == 1 and len(hits) > 1:
            missing = {t for t in seen if group[t] not in groups(best[0][1])}
            best += (max((h for h in hits if h is not best[0]),
                         key=lambda h: (weight(missing & h[1]), weight(h[1]), -h[4])),)
        rank = (*local[:2], weight(seen), *hints, local[2], len(hits), vid)
        candidates.append((rank, seen, best))
    results = []
    remaining_clues = 2
    page = heapq.nlargest(offset + min(limit, 5), candidates)[offset:]
    for rank, seen, best in page:
        info = dict(db.execute("SELECT * FROM videos WHERE video_id=?", (rank[-1],)).fetchone())
        info["matched_keywords"] = [k for t,k in terms.items() if t in seen]
        # Shorten only after ranking. Keep both halves of an adjacent match.
        local_coverage = rank[1]
        weak = 2 * local_coverage <= count
        if weak and len(best) == 2 and abs(best[0][0] - best[1][0]) > 1:
            best = best[:1]
        info["matches"] = [match_info(h, terms, 48 if weak else 140) for i, h in enumerate(best)
                           if not i or not groups(h[1]) <= groups(best[0][1])]
        if weak and remaining_clues:
            clue = title_clue(db, info, terms, best, group)
            if clue:
                info["related_passage"] = clue
                remaining_clues -= 1
        results.append(info)
    data = dict(total=len(candidates), results=results)
    if offset + len(results) < len(candidates):
        data["next_offset"] = offset + len(results)
    return data


def get_context(db, video_id, paragraph, before=2, after=2):
    integer(paragraph, 1, 10**7)
    integer(before, 0, 8)
    integer(after, 0, 8)
    if not isinstance(video_id, str):
        raise ValueError("Invalid video_id")
    rows = db.execute("""SELECT paragraph,text FROM passages WHERE video_id=?
                         AND paragraph BETWEEN ? AND ? ORDER BY paragraph""",
                      (video_id, paragraph-before, paragraph+after)).fetchall()
    center = next((row for row in rows if row["paragraph"] == paragraph), None)
    if center is None:
        raise ValueError("未找到该视频或段落")
    video = db.execute("SELECT * FROM videos WHERE video_id=?", (video_id,)).fetchone()
    # Keep a contiguous window of whole paragraphs, even for a long center.
    remaining = CONTEXT_CHARS - len(center["text"])
    kept = {paragraph}
    for row in sorted(rows, key=lambda r: abs(r["paragraph"] - paragraph)):
        n = row["paragraph"]
        neighbor = n + 1 if n < paragraph else n - 1
        if n != paragraph and neighbor in kept and len(row["text"]) <= remaining:
            kept.add(n)
            remaining -= len(row["text"])
    result = dict(video, paragraphs=[dict(r) for r in rows if r["paragraph"] in kept])
    if len(kept) < len(rows):
        result["truncated"] = True
    return result
