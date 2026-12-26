"""Bounded, read-only review suggestions for compact research spaces."""
from datetime import datetime

from . import review

MAX_MATERIALS = 20
MAX_MEMORIES = 20
MAX_EVIDENCE = 20
MAX_CONTEXT = 4000
MIN_PRIORITY = 60
_SIGNALS = {'limit', 'support', 'conflict', 'insufficient'}


def _when(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def _later(new, old):
    """Only established publication order; neither creation time nor missing dates imply order."""
    a, b = _when(new.get('published')), _when(old.get('published'))
    if not a or not b:
        return False
    if a.date() != b.date():
        return a > b
    # Midnight is also the store representation of date-only input, so cannot prove same-day order.
    if not (a.hour or a.minute or a.second or a.microsecond):
        return False
    if not (b.hour or b.minute or b.second or b.microsecond):
        return False
    return a > b


def _snapshot(item, page, excerpt):
    if (type(page) is not int or not isinstance(excerpt, str) or not excerpt.strip()
            or len(excerpt) > 1000 or not any(p['page'] == page and excerpt in p['text'] for p in item['pages'])):
        return None
    return {'id': item['id'], 'revision': item['revision'], 'title': item['title'],
            'url': item['url'], 'published': item['published'], 'page': page, 'excerpt': excerpt}


def _suggest(statement, evidence, item):
    result = review.assess(statement, [evidence], item)
    if not isinstance(result, dict):
        return None
    priority, signal, match = result.get('priority'), result.get('signal'), result.get('match')
    if (type(priority) is not int or not MIN_PRIORITY <= priority <= 100 or signal not in _SIGNALS
            or not isinstance(match, str) or not match.strip() or len(match) > 1000):
        return None
    snap = _snapshot(item, result.get('page'), result.get('excerpt'))
    return {**snap, 'match': match, 'signal': signal, 'priority': priority} if snap else None


def _order(row):
    date = _when(row.get('published'))
    return (-(date.timestamp() if date else 0), (row.get('title') or '').casefold(),
            row.get('url') or '', row.get('excerpt') or '')


def _sorted_pending(pending):
    return sorted(pending, key=lambda row: (-row['priority'], *_order(row)))


def build(materials, memories, store, asof, snapshot_fn):
    """Scan the 20 newest materials and 20 newest judgments; report excluded scope."""
    rows = [row['item'] for row in materials]
    eligible = [i for i in rows if not i['published'] or i['published'][:10] <= asof]
    def order(item):
        return _order({**item, 'published': item['published'] or item['updated']})
    chosen = sorted(eligible, key=order)[:MAX_MATERIALS]
    items = []
    for row in chosen:
        item = store.get(row['id'])
        if not item['archived'] and item['revision'] == row['revision']:
            items.append(item)
    scope = {'total': len(rows), 'scanned': len(items), 'memoriesTotal': len(memories),
             'memoriesScanned': min(len(memories), MAX_MEMORIES)}
    current = {item['id']: item for item in items}
    assessments = {}

    def context(evidence):
        # Never substitute a current revision for an archived or historical snapshot.
        if evidence.get('stale') or evidence.get('archived'):
            return evidence
        item_id = evidence['id']
        if item_id not in current:
            try:
                current[item_id] = store.get(item_id)
            except ValueError:
                current[item_id] = None
        item = current[item_id]
        if (not item or item['archived'] or item['revision'] != evidence['revision']
                or not _snapshot(item, evidence['page'], evidence['excerpt'])):
            return evidence
        text = '\n'.join(page['text'] for page in item['pages'])[:MAX_CONTEXT]
        return {**evidence, 'context': text}

    def suggest(statement, evidence, item):
        key = (statement, evidence['id'], evidence['revision'], evidence['page'],
               evidence['excerpt'], item['id'], item['revision'])
        if key not in assessments:
            assessments[key] = _suggest(statement, context(evidence), item)
        return assessments[key]

    covered = {e['id'] for m in memories for entry in m['history'] for e in entry['evidence']}
    for index, memory in enumerate(memories):
        memory['pending'] = []
        if index >= MAX_MEMORIES or not memory['history']:
            continue
        reviewed = {(e['id'], e['revision']) for entry in memory['history'] for e in entry['evidence']}
        latest_reviewed = {}
        for item_id, revision in reviewed:
            latest_reviewed[item_id] = max(revision, latest_reviewed.get(item_id, 0))
        # The current judgment's explicit evidence is the comparison basis. Older
        # revisions still protect reviewed identities and trigger revision notices.
        evidence = list({(e['id'], e['revision'], e['page'], e['excerpt']): e
                         for e in memory['history'][0]['evidence']}.values())[:MAX_EVIDENCE]
        statement = memory['history'][0]['statement']
        pending = []
        for item in items:
            if (item['id'], item['revision']) in reviewed:
                continue
            prior = latest_reviewed.get(item['id'], 0)
            if prior and prior < item['revision']:
                snap = snapshot_fn(item, {}, statement)
                snap = _snapshot(item, snap.get('page'), snap.get('excerpt'))
                if snap:
                    pending.append({**snap, 'match': f"已审阅材料由 v{prior} 更新至 v{item['revision']}，请核对新版本。",
                                    'signal': 'insufficient', 'priority': 80})
                continue
            suggestions = [suggest(statement, old, item) for old in evidence if _later(item, old)]
            suggestions = [suggestion for suggestion in suggestions if suggestion]
            if suggestions:
                pending.append(max(suggestions, key=lambda row: row['priority']))
        memory['pending'] = _sorted_pending(pending)
    proposals = []
    for item in items:
        if item['id'] in covered:
            continue
        claim = review.extract_claim(item)
        if not isinstance(claim, dict):
            continue
        statement, reason = claim.get('statement'), claim.get('reason')
        snap = _snapshot(item, claim.get('page'), claim.get('excerpt'))
        if (not snap or not isinstance(statement, str) or not statement.strip() or len(statement) > 4000
                or not any(statement in p['text'] for p in item['pages'])
                or not isinstance(reason, str) or not reason.strip() or len(reason) > 2000):
            continue
        pending = []
        for newer in items:
            if newer['id'] == item['id'] or not _later(newer, snap):
                continue
            suggestion = suggest(statement, snap, newer)
            if suggestion:
                pending.append(suggestion)
        proposals.append({'statement': statement, 'reason': reason, 'evidence': snap,
                          'pending': _sorted_pending(pending)})
    proposals.sort(key=lambda p: (-(p['pending'][0]['priority'] if p['pending'] else 0),
                                  *_order(p['evidence']), p['statement']))
    return proposals, scope
