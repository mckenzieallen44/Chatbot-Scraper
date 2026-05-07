import argparse

def build_parser():
    p = argparse.ArgumentParser()
    p.add_argument("--target", required=True, choices=["catalog", "geneds", "ecampus"])

    #ecampus options (ignored unless target=ecampus)
    p.add_argument("--term", default="SP", choices=["FA", "FA_ACCEL" "SP", "WJ", "SU"]) #trying to add the accel 
    p.add_argument("--year", type=int, default=2022)
    p.add_argument("--subject", default="CSC")
    p.add_argument("--course", dest="course_number", default="201")
    p.add_argument("--filter", dest="course_filter", default="exact", choices=["exact", "contains", "starts"])
    p.add_argument("--next-sems", type=int, default=0)

    return p

def main():
    args = build_parser().parse_args()

    if args.target == "catalog":
        from scraper import catalog
        catalog.main()

    elif args.target == "geneds":
        from scraper import gened
        gened.main()

    elif args.target == "ecampus":
        from scraper import ecampus
        ecampus.main(
            term=args.term,
            year=args.year,
            subject=args.subject,
            course_number=args.course_number,
            course_filter=args.course_filter,
            fetch_details=True,
            next_sems=args.next_sems,
        )

if __name__ == "__main__":
    main()