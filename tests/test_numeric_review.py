#!/usr/bin/env python3
"""Stage headings, ordinary references and adjacent quantities; rebuild the standalone first."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "skills/humanizer-ru/scripts/check_facts.py"
ADAPTER = ROOT / "scripts/facts_adapter.js"
FORMATTERS = ("render", "receipt", "receipt_hint")


def cases():
    extra=[]
    def row(label, before, after, oracle, forward=(), reverse=None):
        extra.extend([(label,before,after,oracle,forward),(label+'/reverse',after,before,oracle,forward if reverse is None else reverse)])
    for label,before,after,old,new in (
     ('duration','Отвели на этап 3 дня.', 'Отвели на этап 4 дня.','3 дня','4 дня'),
     ('weight','Выделили на этап 3 кг сырья.', 'Выделили на этап 4 кг сырья.','3 кг','4 кг'),
     ('percent','Отвели на этап 3% бюджета.', 'Отвели на этап 4% бюджета.','3%','4%'),
     ('grouped','На этап 3 600 рублей.', 'На этап 4 600 рублей.','3 600 рублей','4 600 рублей'),
     ('bare-renumbered','Завершили этап 3.','Завершили этап 4.','этап 3','этап 4')
    ):
     row(label,before,after,'delta',(old,new),(new,old))
    for label,a,b in (
     ('structural-and-real','Этап 1. Собрали узел. Прошли этап 3.', 'Собрали узел. Прошли третий этап.'),
     ('structural-colon','Этап 1: сборка. Прошли этап 3.', 'Сборка. Прошли третий этап.'),
     ('standalone-head','Этап 3. Собрали узел.', 'Третий этап. Собрали узел.'),
     ('colon-head','Этап 3: сборка.', 'Третий этап: сборка.')
    ):
     row(label,a,b,'clean')
    row('no-heading-credit','Этап 3. Собрали узел. Проверили заявку.', 'Собрали узел. Проверили третий этап.', 'event', ('added','третий этап'),('lost','третий этап'))
    row('no-step-credit','Этап 1. Собрали узел. Проверили заявку.', 'Собрали узел. Проверили третий шаг.', 'delta_only',('added','третий шаг'),('lost','третий шаг'))
    for label, a, b in (
     ('md-heading','# Этап 1\n\nПроверили файл.','Проверили файл.'),
     ('bullet-heading','- Этап 1\nПроверили файл.','Проверили файл.'),
     ('dash-heading','Этап 1 — сборка.','Сборка.'),
     ('outline','Этап 1.1: сборка.','Сборка.'),
     ('md-ordinal','# Этап 3\n\nПроверили файл.','# Третий этап\n\nПроверили файл.'),
     ('brackets','Выполнили [этап 3].','Выполнили [третий этап].'),
     ('quantity-wording','Выделили на этап 3 килограмма бумаги.','На этап выделили 3 кг бумаги.'),
     ):
     row(label,a,b,'clean')
    src_repeat = 'Третий этап. Этап 3. Собрали узел. Проверили заявку.'
    dst_repeat = 'Третий этап. Собрали узел. Проверили третий этап.'
    extra += [('already-written',src_repeat,dst_repeat,'count_clean',1),('already-written/reverse',dst_repeat,src_repeat,'count_fewer',2)]
    row('already-post','Этап 3. Проверили заявку.', 'Этап 3. Третий этап. Проверили заявку.', 'event', ('added','Третий этап'),('lost','Третий этап'))
    row('heading-sign','Этап № 3. Сборка.','Этап 3. Сборка.','clean')
    row('heading-sign-delta','Этап № 3. Сборка.','Этап № 4. Сборка.','id_delta',('3','4'),('4','3'))
    row('inline-sign','Выполнили этап № 3.','Выполнили этап 3.','clean')
    row('bold','Выполнить **этап 3**.','Выполнить **третий этап**.','clean')
    row('star-product','Выполнить этап 3*5.','Выполнить третий этап.','includes_event',('added','третий этап'),('lost','третий этап'))
    row('quote','Выполнить "этап 3".','Выполнить "третий этап".','quote_only')
    return extra


def assert_outputs(tc, rows, python, site):
    tc.assertEqual(len(rows), len(site))
    for (label, _, _, oracle, expected), p, j in zip(rows, python, site):
        with tc.subTest(label=label):
            tc.assertEqual(p, j)
            r = p["result"]
            tc.assertEqual(r["service"], [])
            errors = [(e["kind"], e["what"], e["detail"]) for e in r["errors"]]
            flags = [(e["kind"], e["what"]) for e in r["checks"]]
            if oracle in ("count_fewer", "count_clean"):
                tc.assertEqual(r["counts"]["number"], expected)
                tc.assertEqual(errors, [])
                tc.assertEqual(flags, [("fewer", "число")] if oracle == "count_fewer" else [])
            elif oracle == "quote_only":
                tc.assertEqual(errors, [])
                tc.assertEqual(flags, [("lost", "цитата"), ("added", "цитата")])
            elif oracle == "includes_event":
                tc.assertIn((expected[0], "число", expected[1]), errors)
            else:
                tc.assertEqual(flags, [])
                if oracle == "clean":
                    tc.assertEqual(errors, [])
                elif oracle in ("event", "delta_only"):
                    tc.assertEqual(errors, [(expected[0], "число", expected[1])])
                elif oracle in ("delta", "id_delta"):
                    if oracle == "id_delta":
                        errors = [(k,w,d.split()[-1]) for k,w,d in errors]
                    tc.assertCountEqual(errors, [("lost", "число", expected[0]), ("added", "число", expected[1])])
                else:
                    tc.fail("unknown oracle " + oracle)


class NumericReview(unittest.TestCase):
    def test_frozen_comparison(self):
        rows = cases()
        pairs = [[a,b] for _,a,b,_,_ in rows]
        api = runpy.run_path(str(STANDALONE))
        python = []
        for a,b in pairs:
            result = api["compare"](a,b)
            python.append(dict(result=result, **{k:api[k](result) for k in FORMATTERS}))
        site = json.loads(subprocess.run(["node", str(ADAPTER)], input=json.dumps(pairs).encode(),
                          stdout=subprocess.PIPE, check=True, timeout=90).stdout)
        assert_outputs(self, rows, python, site)


if __name__ == "__main__":
    unittest.main()
