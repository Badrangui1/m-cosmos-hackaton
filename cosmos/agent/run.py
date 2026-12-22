"""CLI for the special-conditions procurement agent.

    py run.py --case "..\\M Hackaton Procurement\\Тусгай нөхцөл даалгавар" --out out --today 2026-12-14 --yes
"""
import argparse
import os
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from cosmos_sc.agent import run_agent  # noqa: E402

DEFAULT_CASE = os.path.join(HERE, "..", "M Hackaton Procurement", "Тусгай нөхцөл даалгавар")


def demo_today() -> date:
    """The decision date: COSMOS_TODAY (YYYY-MM-DD) for a demo on fixed case files, else today.
    The Canon quote is dated 2026-11-18 and valid 14 days: demo it with COSMOS_TODAY=2026-12-01."""
    value = os.environ.get("COSMOS_TODAY", "").strip()
    return date.fromisoformat(value) if value else date.today()


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):   # Cyrillic on a Windows console
        stream.reconfigure(encoding="utf-8", errors="replace")
    p =argparse.ArgumentParser(description="Тусгай нөхцөлөөр худалдан авах шийдвэр бэлтгэх агент")
    p.add_argument("--case", default=DEFAULT_CASE, help="худалдан авалтын хавтас (даалгавар xlsx, санал, нотлох баримт)")
    p.add_argument("--out", default="out", help="гаралтын хавтас")
    p.add_argument("--today", type=date.fromisoformat, default=demo_today(),
                   help="YYYY-MM-DD (анхдагч: COSMOS_TODAY орчны хувьсагч, эсвэл өнөөдөр)")
    p.add_argument("--yes", action="store_true", help="шалгах цэгүүдийг автоматаар зөвшөөрөх (demo)")
    p.add_argument("--judgement", default=None,
                   help="ХА мэргэжилтний бичгээр өгөх үнэлгээ (2-р нөхцөл, онцгой биш албан бичиг) --yes-тэй")
    args = p.parse_args(argv)

    result = run_agent(args.case, args.out, args.today, args.yes, judgement=args.judgement)

    s = result["summary"]
    print("\n" + "-" * 70)
    print(f"Нөхцөл:   {s['condition']} (итгэл: {s['confidence']})")
    print(f"Дүн:      {s['amount']:,.2f}₮" if s["amount"] else "Дүн:      -")
    print(f"Арга:     {s['method']}")
    print(f"Анхааруулга / асуулт: {s['flags']} / {s['asks']}")
    print(f"Үр дүн:   {s['outcome']}")
    print(f"Хуудас:   {result['outputs']['sheet']}")
    print(f"Архив:    {result['outputs']['archive']}")
    print(f"Лог:      {os.path.join(args.out, 'agent_run.json')}, {os.path.join(args.out, 'agent_run.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
