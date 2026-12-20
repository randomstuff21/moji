# meikipop/gui/entry_render.py
"""Yomitan-style rendering for dictionary word entries.

Layout:
    furigana (small, above each kanji run)
    WORD (big, bold)
    [deconjugation]  [#frequency]
    [noun] [common]          <- part-of-speech tags, once per group
     1. meaning; meaning
     2. meaning
"""
import html
import re
from typing import List, Optional, Tuple

from PyQt6.QtGui import QColor

from meikipop.config.config import config

MAX_SENSES = 10

# JMdict part-of-speech codes -> short readable labels
POS_LABELS = {
    'n': 'noun', 'n-adv': 'adverbial noun', 'n-t': 'temporal noun', 'n-suf': 'noun suffix',
    'n-pref': 'noun prefix', 'n-pr': 'proper noun', 'pn': 'pronoun', 'num': 'numeric',
    'adj-i': 'i-adjective', 'adj-ix': 'i-adjective (yoi/ii)', 'adj-na': 'na-adjective',
    'adj-no': 'no-adjective', 'adj-pn': 'pre-noun adjectival', 'adj-t': 'taru-adjective',
    'adj-f': 'pre-noun', 'adj-nari': 'nari-adjective (archaic)', 'adj-shiku': 'shiku-adjective (archaic)',
    'adv': 'adverb', 'adv-to': 'adverb (to)', 'aux': 'auxiliary', 'aux-v': 'auxiliary verb',
    'aux-adj': 'auxiliary adjective', 'conj': 'conjunction', 'cop': 'copula', 'ctr': 'counter',
    'exp': 'expression', 'int': 'interjection', 'prt': 'particle', 'pref': 'prefix', 'suf': 'suffix',
    'unc': 'unclassified',
    'v1': 'ichidan verb', 'v1-s': 'ichidan verb (kureru)', 'vz': 'ichidan verb (zuru)',
    'v5u': 'godan verb', 'v5k': 'godan verb', 'v5g': 'godan verb', 'v5s': 'godan verb',
    'v5t': 'godan verb', 'v5n': 'godan verb', 'v5b': 'godan verb', 'v5m': 'godan verb',
    'v5r': 'godan verb', 'v5k-s': 'godan verb (iku)', 'v5r-i': 'godan verb (irregular)',
    'v5aru': 'godan verb (aru)', 'v5u-s': 'godan verb (special)',
    'vk': 'kuru verb', 'vs': 'suru verb', 'vs-i': 'suru verb', 'vs-s': 'suru verb (special)',
    'vs-c': 'su verb', 'vn': 'nu verb (irregular)', 'vr': 'ru verb (irregular)',
    'vi': 'intransitive', 'vt': 'transitive',
}

# JMdict misc codes -> labels
TAG_LABELS = {
    'uk': 'usually kana', 'arch': 'archaic', 'col': 'colloquial', 'hon': 'honorific',
    'hum': 'humble', 'pol': 'polite', 'sl': 'slang', 'vulg': 'vulgar', 'derog': 'derogatory',
    'abbr': 'abbreviation', 'on-mim': 'onomatopoeia', 'obs': 'obsolete', 'rare': 'rare',
    'fam': 'familiar', 'fem': 'female term', 'male': 'male term', 'id': 'idiom',
    'yoji': 'four-character idiom', 'joc': 'jocular', 'poet': 'poetic', 'form': 'formal',
    'chn': "children's language", 'sens': 'sensitive', 'net-sl': 'internet slang',
    'dated': 'dated', 'hist': 'historical', 'proverb': 'proverb', 'company': 'company name',
}

_KANA = re.compile(r'[\u3040-\u309f\u30a0-\u30ffー]')


def _to_hira(text: str) -> str:
    return ''.join(chr(ord(c) - 0x60) if '\u30a1' <= c <= '\u30f6' else c for c in text)


def split_furigana(written: str, reading: str) -> List[Tuple[str, Optional[str]]]:
    """Split a word into (text, furigana-or-None) parts, e.g. 見に行く/みにいく ->
    [('見','み'), ('に',None), ('行','い'), ('く',None)]. Falls back to one part."""
    if not reading or reading == written:
        return [(written, None)]
    runs = []  # (text, is_kana)
    for ch in written:
        is_kana = bool(_KANA.match(ch))
        if runs and runs[-1][1] == is_kana:
            runs[-1] = (runs[-1][0] + ch, is_kana)
        else:
            runs.append((ch, is_kana))
    if all(k for _, k in runs):
        return [(written, None)]
    pattern = ''.join(re.escape(_to_hira(t)) if k else '(.+?)' for t, k in runs)
    match = re.fullmatch(pattern, _to_hira(reading))
    if not match:
        return [(written, reading)]
    groups = iter(match.groups())
    return [(t, None) if k else (t, next(groups)) for t, k in runs]


def _blend(fg_hex: str, bg_hex: str, amount: float) -> str:
    fg, bg = QColor(fg_hex), QColor(bg_hex)
    mix = lambda a, b: round(a * amount + b * (1 - amount))
    return QColor(mix(fg.red(), bg.red()), mix(fg.green(), bg.green()), mix(fg.blue(), bg.blue())).name()


def _pill(label: str, font_px: int) -> str:
    bg = _blend(config.color_highlight_word, config.color_background, 0.18)
    return (f'<span style="background-color:{bg}; color:{config.color_foreground}; '
            f'font-size:{font_px}px;">&nbsp;{html.escape(label)}&nbsp;</span>')


def render_word_entry(entry) -> Tuple[str, int, int]:
    """Returns (html, longest_header_chars, longest_definition_chars) for sizing."""
    e = html.escape
    fs_head = config.font_size_header
    fs_def = config.font_size_definitions
    fs_small = max(fs_def - 3, 9)
    fs_ruby = max(int(fs_head * 0.65), 10)

    # --- word with furigana, as a 2-row table (Qt rich text has no <ruby>) ---
    parts = split_furigana(entry.written_form, entry.reading)
    top = ''.join(f'<td align="center" style="padding:0 1px;"><span style="font-size:{fs_ruby}px; '
                  f'color:{config.color_highlight_reading};">{e(r) if r else "&nbsp;"}</span></td>'
                  for _, r in parts)
    bottom = ''.join(f'<td align="center" style="padding:0 1px;"><span style="font-size:{fs_head + 6}px; '
                     f'font-weight:700; color:{config.color_highlight_word};">{e(t)}</span></td>'
                     for t, _ in parts)
    word_html = f'<table cellspacing="0" cellpadding="0"><tr>{top}</tr><tr>{bottom}</tr></table>'

    # --- small info line: deconjugation and frequency ---
    info = []
    if entry.deconjugation_process and config.show_deconjugation:
        deconj = ' ← '.join(p for p in entry.deconjugation_process if p)
        if deconj:
            info.append(f'<span style="font-size:{fs_small}px; color:{config.color_foreground};">{e(deconj)}</span>')
    if config.show_frequency and entry.freq < 999_999:
        info.append(_pill(f'#{entry.freq}', fs_small))
    info_html = f'<div style="margin-top:2px;">{" ".join(info)}</div>' if info else ''

    # --- senses, grouped by part of speech like Yomitan ---
    senses = entry.senses[:MAX_SENSES]
    blocks, longest_def, last_pos, number = [], 0, None, 0
    rows = []

    def flush():
        if rows:
            blocks.append(f'<table cellspacing="0" cellpadding="1" style="margin-top:2px;">{"".join(rows)}</table>')
            rows.clear()

    for sense in senses:
        pos = tuple(sense.get('pos', []))
        if pos != last_pos:
            flush()
            labels = list(dict.fromkeys(POS_LABELS.get(p, p) for p in pos))
            if labels:
                blocks.append(f'<div style="margin-top:6px;">{" ".join(_pill(l, fs_small) for l in labels)}</div>')
            last_pos = pos
        number += 1
        tags = ''.join(_pill(TAG_LABELS.get(t, t), fs_small) + ' ' for t in sense.get('tags', []))
        glosses = '; '.join(sense.get('glosses', []))
        longest_def = max(longest_def, len(glosses) + 4)
        rows.append(f'<tr><td valign="top" style="padding-right:6px;"><span style="font-size:{fs_def}px; '
                    f'color:{config.color_foreground};">{number}.</span></td>'
                    f'<td><span style="font-size:{fs_def}px; color:{config.color_foreground};">'
                    f'{tags}{e(glosses)}</span></td></tr>')
    flush()

    header_chars = len(entry.written_form) * 2
    return word_html + info_html + ''.join(blocks), header_chars, longest_def
