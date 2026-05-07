"""
Fetch a single course and its sections from the database.

Usage:
    python fetch.py --course-code "CSC 106" --json
"""

import argparse
import json

from models import get_course, init_db


def main():
    parser = argparse.ArgumentParser(description="Fetch a course and its sections from the database.")
    parser.add_argument("--course-code", required=True, help="Course code to fetch (e.g., 'CSC 106').")
    parser.add_argument("--json", action="store_true", help="Output as JSON.")
    args = parser.parse_args()

    init_db()
    course = get_course(args.course_code)

    if not course:
        print(f"No course found with code {args.course_code}")
        return

    if args.json:
        print(json.dumps(course.to_dict(), indent=2))
    else:
        print(f"{course.get_course_code()}: {course.get_title()}")
        print(course.get_description() or "(no description)")
        print(f"Instructors: {', '.join(course.get_instructors())}")
        print("Sections:")
        for section in course.sections:
            status = f"{section.enrollment}/{section.capacity} seats" if section.capacity else "seats N/A"
            print(f"  #{section.class_number} {section.section_code}-{section.section_type} [{section.status}] - {status}")


if __name__ == "__main__":
    main()
