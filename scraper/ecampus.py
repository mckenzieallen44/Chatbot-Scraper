"""
URI eCampus Course Scraper (Robust Version with Schedule Parsing)

This script automates the retrieval of course data from URI's PeopleSoft eCampus system.
It is engineered to handle:
1. Iframe context switching.
2. AJAX partial page refreshes.
3. "Processing" overlays.
4. "Student SS Warning" (>50 results confirmation).
5. HTML Parsing of Course and Section data.
6. Navigation into/out of Class Details for seat counts.
7. Parsing of Day/Time strings into structured lists.

ADDED
Historical data collection
- PeopleSoft does not send semesters and year (ie Fall 2025) to the backend.
- It sends a 4-digit code like 2259 (STRM code).
- We can change the <option value="..."> in the TERM dropdown to request older terms, even if they don't show up in the dropdown list.

"""

import logging
import re
import time

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import List, Literal, Optional

# Third-party imports
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait
#from webdriver_manager.chrome import ChromeDriverManager

from models import (
    add_or_update_catalog_course,
    add_or_update_ecampus_section,
    get_catalog_course,
)

# Configure logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Constants
URI_ECAMPUS_URL = "https://ecampus-cs-prd.uri.edu/psp/sa_crse_cat/EMPLOYEE/SA/c/COMMUNITY_ACCESS.CLASS_SEARCH.GBL?"
DEFAULT_TIMEOUT = 20
DEFAULT_RETRIES = 10

# PeopleSoft specific IDs
IDS = {
    "IFRAME": "ptifrmtgtframe",
    "LOADING_SPINNER": "WAIT_win0",
    # Search Form
    "TERM": "CLASS_SRCH_WRK2_STRM$35$",
    "SUBJECT": "SSR_CLSRCH_WRK_SUBJECT_SRCH$0",
    "CAREER": "SSR_CLSRCH_WRK_ACAD_CAREER$1",
    "COURSE_NUM": "SSR_CLSRCH_WRK_CATALOG_NBR$2",
    "MATCH_TYPE": "SSR_CLSRCH_WRK_SSR_EXACT_MATCH1$2",
    "CAMPUS": "SSR_CLSRCH_WRK_CAMPUS$3",
    "MODE": "SSR_CLSRCH_WRK_INSTRUCTION_MODE$4",
    "OPEN_ONLY": "SSR_CLSRCH_WRK_SSR_OPEN_ONLY$5",
    "SEARCH_BTN": "CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH",
    "WARNING_OK_BTN": "[id='#ICSave']",
    # Results Page
    "RESULTS_BOX": "win0divSSR_CLSRSLT_WRK_GROUPBOX1",
    # Detail Page
    "DETAIL_CONTAINER": "win0divDERIVED_CLSRCH_GROUPBOX2",  # Element that confirms we are on detail page
    "BACK_BTN": "CLASS_SRCH_WRK2_SSR_PB_BACK",
    "DETAIL_CAPACITY": "SSR_CLS_DTL_WRK_ENRL_CAP",
    "DETAIL_ENROLLMENT": "SSR_CLS_DTL_WRK_ENRL_TOT",
    "DETAIL_AVAILABLE": "SSR_CLS_DTL_WRK_AVAILABLE_SEATS",
    "DETAIL_WAIT_CAP": "SSR_CLS_DTL_WRK_WAIT_CAP",
    "DETAIL_WAIT_TOT": "SSR_CLS_DTL_WRK_WAIT_TOT",
}

# =============================================================================
# Type Definitions and Mappings
# =============================================================================


@dataclass
class Section:
    course_code: str  # e.g., "CSC 106"
    class_number: str  # e.g., "3008"
    section_code: str  # e.g., "0001"
    section_type: str  # e.g., "LEC", "LAB"
    days_times: str  # e.g., "TuTh 2:00PM - 3:15PM"
    room: str  # e.g., "White Hall room 205"
    instructor: str  # e.g., "Victor Fay-Wolfe"
    dates: str  # e.g., "09/03/2025 - 12/09/2025"
    status: str  # e.g., "Open", "Closed"
    click_id: str  # The HTML ID needed to click this specific class number

    # Parsed Schedule: List of [Day, StartTime24h, EndTime24h]
    # e.g. [['Tu', '14:00', '15:15'], ['Th', '14:00', '15:15']]
    schedule: List[List[str]] = field(default_factory=list)

    # Detailed fields (fetched via click navigation)
    capacity: Optional[int] = None
    enrollment: Optional[int] = None
    available: Optional[int] = None
    wait_cap: Optional[int] = None
    wait_tot: Optional[int] = None

    def __repr__(self):
        details = ""
        if self.capacity is not None:
            details = (
                f" | Seats: {self.available}/{self.capacity} (Enrl: {self.enrollment})"
            )

        schedule_str = ""
        if self.schedule:
            schedule_str = f" | Sched: {self.schedule}"

        return f"  [{self.status}] {self.section_code}-{self.section_type} (#{self.class_number}){details}{schedule_str} | {self.instructor}"

    def to_dict(self):
        return asdict(self)


@dataclass
class Course:
    code: str  # e.g., "CSC 106"
    title: str  # e.g., "CSC 106 - The Joy of Programming"
    sections: List[Section] = field(default_factory=list)

    def __repr__(self):
        return f"<Course: {self.code} ({len(self.sections)} sections)>"

    def to_dict(self):
        return asdict(self)


CareerMap = {
    "graduate": "Graduate",
    "graduate-online": "Graduate Online",
    "non-degree": "Non Degree",
    "undergraduate": "Undergraduate",
    "undergraduate-online": "Undergraduate Online",
}
CareerType = Literal[
    "graduate", "graduate-online", "non-degree", "undergraduate", "undergraduate-online"
]

CampusMap = {
    "kingston": "URI Kingston Campus",
    "bay-campus": "URI Narragansett Bay Campus",
    "nursing-providence": "Nursing Ed. Center, Providence",
    "providence-shepard": "URI Providence Shepard Campus",
    "study-away": "URI Study Away",
    "alton-jones": "URI W. Alton Jones Campus",
    "hs-concurrent": "URI H.S. Concurrent Enrollment",
    "online": "URI Online",
}
CampusType = Literal[
    "kingston",
    "bay-campus",
    "nursing-providence",
    "providence-shepard",
    "study-away",
    "alton-jones",
    "hs-concurrent",
    "online",
]

ModeMap = {
    "in-person": "In person",
    "online": "Online",
    "hybrid": "Blended (in person and online)",
}
ModeType = Literal["in-person", "online", "hybrid"]

TermMap= {
    "FA": "Fall",
    "SP": "Spring",
    "SU": "Summer",
    "WJ": "Winter J",
    "FA_ACCEL": "Accelerated Online Fall"
}
TermType = Literal["FA", "SP", "SU", "WJ", "FA_ACCEL"] #might need to look into adding like spring/summer accel too

CourseFilterMap = {
    "exact": "is exactly",
    "contains": "contains",
    "gte": "greater than or equal to",
    "lte": "less than or equal to",
}
CourseFilterType = Literal["exact", "contains", "gte", "lte"]

#The last digit of the 4 digit STRM code corresponds to the semester type
#Spring 2026 -> 2261  (so Spring uses "1")
#Fall 2026 -> 2269  (so Fall uses "9")
#**come back to add accelerate fall sem
TERM_DIGIT_MAP = {
    "SP": "1",  # Spring
    "SU": "6",  # Summer
    "WJ": "0",  # Winter J
    "FA": "9",  # Fall
    "FA_ACCEL": "8", #accel fall, I dont think any eng or cs classes are offered here 
    #need acell fall too
}

class PeopleSoftScraper:
    def __init__(self, headless: bool = True): #should this be true let me know
        self.options = Options()

        if headless:
            self.options.add_argument("--headless=new")

        #add FOR DOCKER
        #big fixes for Docker Chrome crashes:
        self.options.add_argument("--no-sandbox")
        self.options.add_argument("--disable-dev-shm-usage")
        self.options.add_argument("--disable-gpu")
        self.options.add_argument("--window-size=1920,1080")
        self.options.add_argument("--disable-blink-features=AutomationControlled")

        #Docker (Linux) browser is chromium:
        self.options.binary_location = "/usr/bin/chromium"

        self.options.add_argument(
            "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        service = ChromeService("/usr/bin/chromedriver")

        self.driver = webdriver.Chrome(service = service, options = self.options)
        self.wait = WebDriverWait(self.driver, DEFAULT_TIMEOUT)
        self.current_strm: str | None = None 


    #authentication function
    def _ensure_authenticated(self, timeout: int = 180):
        try:
            WebDriverWait(self.driver, 5).until(
                EC.presence_of_element_located((By.ID, IDS["IFRAME"]))
        )
            return
        except TimeoutException:
            pass

        logger.warning(
            "Please complete URI SSO/MyApps login in the opened browser window..."
        )

        WebDriverWait(self.driver, timeout).until(
            EC.presence_of_element_located((By.ID, IDS["IFRAME"]))
        )


    def _wait_for_spinner(self):
        try:
            WebDriverWait(self.driver, 2).until(
                EC.visibility_of_element_located((By.ID, IDS["LOADING_SPINNER"]))
            )
            WebDriverWait(self.driver, 30).until(
                EC.invisibility_of_element_located((By.ID, IDS["LOADING_SPINNER"]))
            )
        except TimeoutException:
            pass

    def _switch_to_iframe(self):
        self.driver.switch_to.default_content()
        try:
            frame = self.wait.until(
                EC.presence_of_element_located((By.ID, IDS["IFRAME"]))
            )
            self.driver.switch_to.frame(frame)
        except TimeoutException:
            frame = self.wait.until(
                EC.presence_of_element_located((By.TAG_NAME, "iframe"))
            )
            self.driver.switch_to.frame(frame)

    def _safe_find(self, element_id: str) -> WebElement:
        return self.wait.until(EC.visibility_of_element_located((By.ID, element_id)))

    def _safe_click(self, element_id: str):
        retries = DEFAULT_RETRIES
        while retries > 0:
            try:
                el = self.wait.until(EC.element_to_be_clickable((By.ID, element_id)))
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center'});", el
                )
                time.sleep(0.2)
                el.click()
                return
            except (ElementClickInterceptedException, ElementNotInteractableException):
                el = self.driver.find_element(By.ID, element_id)
                self.driver.execute_script("arguments[0].click();", el)
                self._wait_for_spinner()
                return
            except StaleElementReferenceException:
                retries -= 1
                time.sleep(0.005 * (DEFAULT_RETRIES - retries))
                logger.warning(
                    f"Stale element encountered clicking {element_id}. Retrying..."
                )
                self._switch_to_iframe()

        raise Exception(f"Failed to click element {element_id} after retries.")

    def _safe_select(self, element_id: str, visible_text: str):
        retries = DEFAULT_RETRIES
        while retries > 0:
            try:
                el = self._safe_find(element_id)
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center'});", el
                )

                select = Select(el)

                #Some PeopleSoft dropdowns start with nothing selected; don't crash on that.
                try:
                    current = select.first_selected_option.text.strip()
                    if current == visible_text.strip():
                        return
                except Exception:
                    pass

                select.select_by_visible_text(visible_text)



                el = self._safe_find(element_id)
                select = Select(el)
                current_val = select.first_selected_option.text.strip()
                if visible_text in current_val:
                    return
                else:
                    if retries < DEFAULT_RETRIES // 2:
                        logger.warning(
                            f"Selection mismatch. Wanted '{visible_text}', got '{current_val}'."
                        )
                    retries -= 1
                    time.sleep(0.005 * (DEFAULT_RETRIES - retries))
            except StaleElementReferenceException:
                retries -= 1
                self._switch_to_iframe()
        raise Exception(f"Failed to set dropdown {element_id} to '{visible_text}'")

    def _safe_type(self, element_id: str, text: str):
        el = self._safe_find(element_id)
        el.clear()
        el.send_keys(text)
        val = el.get_attribute("value")
        if val != text:
            self.driver.execute_script(f"arguments[0].value = '{text}';", el)

    def _handle_warning_if_present(self):
        try:
            warning_btn = WebDriverWait(self.driver, 3).until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, IDS["WARNING_OK_BTN"]))
            )
            logger.info(
                "Warning: Search returned >50 classes. Confirming to proceed..."
            )
            warning_btn.click()
            self._wait_for_spinner()
        except TimeoutException:
            pass
    #term code builder:
    #peoplesoft sends a 4 dig STRM code breakdown:
        #"2" + last two digits of year + semester digit
    #Fall 2026 -> 2269
    #Spring 2026 -> 2261
    #Fall 2022   -> 2229
    #this idea will work so can access past term data instead of using drop down

    def _compute_strm(self, term: TermType, year: int) -> str:
        yy = str(year)[-2:]               #2022 -> 22
        term_digit = TERM_DIGIT_MAP[term] #FA -> 9
        return f"2{yy}{term_digit}"

    #edit the dropdown value
    #forces the dropdown to select the optuon whose value is the STRM code
    #will bypass the public dropdown limitations and ensure search request is going out with correct strm term code


    def _force_term_strm(self, strm_value: str):
        self.current_strm = strm_value
        term_select = self._safe_find(IDS["TERM"])
        sel = Select(term_select)

        #Pick an option that definitely exists (first non-empty option).
        carrier_opt = None
        for opt in sel.options:
            val = (opt.get_attribute("value") or "").strip()
            txt = (opt.text or "").strip()
            if val and txt:
                carrier_opt = opt
                break

        if carrier_opt is None:
            raise Exception("Could not find a TERM option to overwrite.")

        carrier_text = carrier_opt.text.strip()

        #overwrite the option's value="..." with our requested STRM code.
        self.driver.execute_script(
            "arguments[0].setAttribute('value', arguments[1]);",
            carrier_opt,
            strm_value,
        )

        #select the carrier option (text still exists, value is now our STRM).
        sel = Select(self._safe_find(IDS["TERM"]))
        sel.select_by_visible_text(carrier_text)

        #trigger change event in case PeopleSoft needs it.
        self.driver.execute_script(
            "arguments[0].dispatchEvent(new Event('change', {bubbles:true}));",
            self._safe_find(IDS["TERM"]),
        )

    def _parse_schedule(self, raw_text: str) -> List[List[str]]:
        """
        Parses a time string into a list of scheduled repeats.
        Input: "TuTh 2:00PM - 3:15PM"
        Output: [['Tu', '14:00', '15:15'], ['Th', '14:00', '15:15']]

        Also handles mixed formats like: "Mo 8:00AM-9:00AM We 10:00AM-11:00AM"
        """
        if not raw_text or raw_text.strip() == "TBA":
            return []

        schedule = []

        # Regex to match a block: (Days) (StartTime - EndTime)
        # 1. Days: One or more abbreviated days (Mo, Tu, We, Th, Fr, Sa, Su)
        # 2. Time: Digit:Digit[AM/PM] - Digit:Digit[AM/PM]
        pattern = r"((?:Mo|Tu|We|Th|Fr|Sa|Su|\s)+)(\d{1,2}:\d{2}[AP]M\s*-\s*\d{1,2}:\d{2}[AP]M)"

        matches = re.finditer(pattern, raw_text)

        for match in matches:
            days_part = match.group(1)
            time_part = match.group(2)

            # Extract start and end times
            time_split = re.search(
                r"(\d{1,2}:\d{2}[AP]M)\s*-\s*(\d{1,2}:\d{2}[AP]M)", time_part
            )
            if not time_split:
                continue

            start_str, end_str = time_split.groups()

            try:
                start_24 = datetime.strptime(start_str, "%I:%M%p").strftime("%H:%M")
                end_24 = datetime.strptime(end_str, "%I:%M%p").strftime("%H:%M")
            except ValueError:
                logger.warning(f"Failed to parse time format: {time_part}")
                continue

            # Extract individual days from the days part
            days = re.findall(r"(Mo|Tu|We|Th|Fr|Sa|Su)", days_part)

            for day in days:
                schedule.append([day, start_24, end_24])

        return schedule

    def _parse_course_code(self, title: str, fallback_subject: Optional[str]) -> str:
        """Return the course code (e.g., 'CSC 106') extracted from the title."""
        match = re.search(r"([A-Z]{2,4}\s*\d{3}[A-Z]?)", title)
        if match:
            return match.group(1).replace("  ", " ")
        if fallback_subject:
            return fallback_subject
        return title.strip()

    def extract_initial_results(self, subject: Optional[str] = None) -> List[Course]:
        """Parses the main search results table to get list of courses and sections."""
        logger.info("Parsing basic results list...")
        soup = BeautifulSoup(self.driver.page_source, "html.parser")
        courses_data = []

        course_divs = soup.find_all(
            "div", id=re.compile(r"^win0divSSR_CLSRSLT_WRK_GROUPBOX2\$\d+")
        )

        if not course_divs:
            logger.warning("No course containers found in results.")
            return []

        for div in course_divs:
            title_div = div.find(
                "div", id=re.compile(r"^win0divSSR_CLSRSLT_WRK_GROUPBOX2GP\$\d+")
            )
            course_title = "Unknown Course"
            if title_div:
                raw_title = title_div.get_text(separator=" ", strip=True)
                course_title = raw_title.replace("Collapse section", "").strip()

            course_code = self._parse_course_code(course_title, subject)
            course_obj = Course(title=course_title, code=course_code)

            rows = div.find_all("tr", id=re.compile(r"^trSSR_CLSRCH_MTG1\$\d+_row\d+"))

            for row in rows:

                def get_clean_text(elem_id_prefix):
                    el = row.find(id=re.compile(rf"^{elem_id_prefix}\$\d+"))
                    return el.get_text(separator=" ", strip=True) if el else ""

                class_nbr = get_clean_text("MTG_CLASS_NBR")
                days_times = get_clean_text("MTG_DAYTIME")
                room = get_clean_text("MTG_ROOM")
                instructor = get_clean_text("MTG_INSTR")
                dates = get_clean_text("MTG_TOPIC")

                raw_section = get_clean_text("MTG_CLASSNAME")
                section_code = ""
                section_type = ""
                if "-" in raw_section:
                    parts = raw_section.split("-")
                    section_code = parts[0].strip()
                    type_part = parts[1].strip().split(" ")[0]
                    section_type = type_part
                else:
                    section_code = raw_section

                status = "Unknown"
                status_div = row.find(
                    "div", id=re.compile(r"^win0divDERIVED_CLSRCH_SSR_STATUS_LONG\$\d+")
                )
                if status_div:
                    img = status_div.find("img")
                    if img and "alt" in img.attrs:
                        status = img["alt"]

                click_id = ""
                nbr_link = row.find("a", id=re.compile(r"^MTG_CLASS_NBR\$\d+"))
                if nbr_link and "id" in nbr_link.attrs:
                    click_id = nbr_link["id"]

                #parse the schedule
                parsed_schedule = self._parse_schedule(days_times)

                section_obj = Section(
                    course_code=course_code,
                    class_number=class_nbr,
                    section_code=section_code,
                    section_type=section_type,
                    days_times=days_times,
                    room=room,
                    instructor=instructor,
                    dates=dates,
                    status=str(status),
                    click_id=str(click_id),
                    schedule=parsed_schedule,
                )
                course_obj.sections.append(section_obj)

            courses_data.append(course_obj)

        return courses_data

    def parse_section_details(self, section: Section):
        """Parses the Detail View page to update section with seat counts."""
        soup = BeautifulSoup(self.driver.page_source, "html.parser")

        def get_int_by_id(element_id):
            el = soup.find(id=element_id)
            if el:
                try:
                    return int(el.get_text(strip=True))
                except ValueError:
                    return 0
            return 0

        section.capacity = get_int_by_id(IDS["DETAIL_CAPACITY"])
        section.enrollment = get_int_by_id(IDS["DETAIL_ENROLLMENT"])
        section.available = get_int_by_id(IDS["DETAIL_AVAILABLE"])
        section.wait_cap = get_int_by_id(IDS["DETAIL_WAIT_CAP"])
        section.wait_tot = get_int_by_id(IDS["DETAIL_WAIT_TOT"])

        logger.info(
            f"Scraped details for #{section.class_number}: {section.available}/{section.capacity} seats available."
        )

    def _fetch_section_details_with_retry(self, section: Section, max_retries: int = 2) -> bool:
        """
        Attempt to fetch section details with retry logic.

        Args:
            section: The section to fetch details for
            max_retries: Maximum number of retry attempts

        Returns:
            bool: True if successful, False if failed after all retries
        """
        for attempt in range(max_retries + 1):
            try:
                # 1. Click into Detail Page
                self._safe_click(section.click_id)
                self._wait_for_spinner()

                # Wait for Detail Page element to be visible
                self.wait.until(
                    EC.visibility_of_element_located(
                        (By.ID, IDS["DETAIL_CONTAINER"])
                    )
                )

                # 2. Scrape Data
                self.parse_section_details(section)

                # 3. Go Back to Results
                self._safe_click(IDS["BACK_BTN"])
                self._wait_for_spinner()

                # Wait for Results Page to reload
                self.wait.until(
                    EC.visibility_of_element_located((By.ID, IDS["RESULTS_BOX"]))
                )

                # Important: Re-switch to iframe just in case context was lost
                self._switch_to_iframe()

                return True

            except Exception as e:
                if attempt < max_retries:
                    logger.warning(
                        f"Failed to get details for section {section.class_number} "
                        f"(attempt {attempt + 1}/{max_retries + 1}): {str(e)[:100]}. Retrying..."
                    )
                    # Attempt to recover: try going back if we are stuck on detail page
                    try:
                        self._safe_click(IDS["BACK_BTN"])
                        self._wait_for_spinner()
                        self._switch_to_iframe()
                        time.sleep(1)  # Brief pause before retry
                    except Exception:
                        pass
                else:
                    logger.error(
                        f"Failed to get details for section {section.class_number} "
                        f"after {max_retries + 1} attempts: {str(e)[:100]}"
                    )
                    # Final recovery attempt
                    try:
                        self._safe_click(IDS["BACK_BTN"])
                        self._wait_for_spinner()
                        self._switch_to_iframe()
                    except Exception:
                        pass
                    return False

        return False

    def enrich_with_details(self, courses: List[Course]): #adding to see if duplicates
        """
        Iterates through all sections, navigating into the detail page for each
        to fetch seat counts, then navigating back. Includes retry logic for failures.
        """
        logger.info("Starting deep scrape for seat counts...")

        failed_sections = []

        for course in courses:
            logger.info(f"Processing course: {course.title}")

            #make sure selium clicks each section details page and pulls seat count for every section
            for section in course.sections:
                if not section.click_id:
                    logger.warning(
                        f"No click ID for section {section.class_number}, skipping details."
                    )
                    continue

                logger.info(f"Clicking for details: #{section.class_number} ({section.section_code}-{section.section_type})")
            
                success = self._fetch_section_details_with_retry(section, max_retries=2)

                if not success:
                    failed_sections.append({
                        "course_code": section.course_code,
                        "course_title": course.title,
                        "class_number": section.class_number,
                        "section_code": section.section_code,
                        "section_type": section.section_type,
                    })

        # Log failed sections to file if any
        if failed_sections:
            self._log_failed_sections(failed_sections)
            logger.warning(
                f"Failed to fetch details for {len(failed_sections)} sections. "
                f"See scraper_errors.log for details."
            )

    def _log_failed_sections(self, failed_sections: List[dict]):
        """Log failed sections to a file for later review."""
        import json
        from datetime import datetime

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            with open("scraper_errors.log", "a") as f:
                f.write(f"\n{'=' * 80}\n")
                f.write(f"Timestamp: {timestamp}\n")
                f.write(f"Failed Sections Count: {len(failed_sections)}\n")
                f.write(f"{'=' * 80}\n")
                for section in failed_sections:
                    f.write(f"\n{json.dumps(section, indent=2)}\n")
                f.write(f"{'=' * 80}\n\n")
            logger.info(f"Logged {len(failed_sections)} failed sections to scraper_errors.log")
        except Exception as e:
            logger.error(f"Failed to write to scraper_errors.log: {e}")
    
    #search fuction
    def search(
        self,
        term: TermType,
        year: int,
        subject: str,
        course_number: str,
        course_filter: CourseFilterType = "exact",
        career: Optional[CareerType] = None,
        campus: Optional[CampusType] = None,
        mode: Optional[ModeType] = None,
        #accelerated_online: bool = True,   #trying to change this to true and see what happens
        fetch_details: bool = True,  # Flag to toggle deep scraping
    ):
        #term_display = f"{'Accelerated Online ' if accelerated_online else ''}{TermMap[term]} {year}"
        term_display = f"{TermMap[term]} {year}"

        match_display = CourseFilterMap[course_filter]

        try:
            logger.info("Navigating to eCampus...")
            self.driver.get(URI_ECAMPUS_URL)
            self._switch_to_iframe()
            self._wait_for_spinner()

            #compute STRM and force term
            target_strm = self._compute_strm(term, year)
            logger.info(f"Selecting Term: {term_display} -> STRM={target_strm}")
            self._force_term_strm(target_strm)

            #after forcing term, let PeopleSoft update the page state
            self._wait_for_spinner()
            self._switch_to_iframe()

            #pre-check subject exists for this term
            try:
                subj_select = Select(self._safe_find(IDS["SUBJECT"]))
                subj_texts = {(opt.text or "").strip().upper() for opt in subj_select.options}
                wanted = subject.strip().upper()

                if wanted not in subj_texts:
                    logger.info(
                        f"Pending term info for {term_display} (STRM={target_strm}). "
                        f"Subject '{subject}' is not posted yet, so this term will be checked again later."
                    )
                    return []
            
            except Exception as e:
                logger.warning(
                    f"Could not verify subject dropdown for STRM={target_strm} (treating as unavailable): {str(e)[:120]}"
                )
                return []

            logger.info(f"Selecting Subject: {subject}")
            self._safe_select(IDS["SUBJECT"], subject)

            logger.info(f"Entering Course Number: {course_number} ({match_display})")
            self._safe_type(IDS["COURSE_NUM"], course_number)
            self._safe_select(IDS["MATCH_TYPE"], match_display)

            if career:
                self._safe_select(IDS["CAREER"], CareerMap[career])
            else:
                self._safe_select(IDS["CAREER"], " ")

            if campus:
                self._safe_select(IDS["CAMPUS"], CampusMap[campus])
            else:
                self._safe_select(IDS["CAMPUS"], " ")

            if mode:
                self._safe_select(IDS["MODE"], ModeMap[mode])
            else:
                self._safe_select(IDS["MODE"], " ")

            try:
                chk = self.wait.until(EC.presence_of_element_located((By.ID, IDS["OPEN_ONLY"])))
                if chk.is_selected():
                    self._safe_click(IDS["OPEN_ONLY"])
            except TimeoutException:
                pass

            logger.info("Submitting Search...")
            self._safe_click(IDS["SEARCH_BTN"])
            self._wait_for_spinner()
            self._handle_warning_if_present()

            #logger.info("Waiting for results...")
            #self.wait.until(EC.visibility_of_element_located((By.ID, IDS["RESULTS_BOX"])))

            logger.info("Waiting for results...")

            try:
                self.wait.until(
                    EC.visibility_of_element_located((By.ID, IDS["RESULTS_BOX"]))
                )
            except TimeoutException:
                logger.info(
                    f"Pending or unavailable term info for {term_display} (STRM={target_strm}). "
                    f"No results box appeared, so this term will be checked again later."
                )
                return []

            # Parse results
            courses = self.extract_initial_results(subject)
            logger.info(f"Found {len(courses)} courses (basic info).")

            if fetch_details:
                self.enrich_with_details(courses)

            # Print results
            print("\n" + "=" * 60)
            print(f"SEARCH RESULTS: {subject} {course_number}")
            print("=" * 60)

            for course in courses:
                print(f"\n{course.title}")
                print("-" * len(course.title))
                if not course.sections:
                    print("  No sections found.")
                for section in course.sections:
                    print(section)

            print("\n" + "=" * 60 + "\n")
            return courses

        except Exception as e:
            logger.error(f"Scrape failed: {e}")
            self.driver.save_screenshot("error_state.png")
            raise
        finally:
            self.driver.quit()           


    def _force_term_strm(self, strm_value: str):
        self.current_strm = strm_value

        term_select = self._safe_find(IDS["TERM"])
        sel = Select(term_select)

        #pick carrier option that definitely exists (first non-empty option)
        carrier_opt = None
        for opt in sel.options:
            val = (opt.get_attribute("value") or "").strip()
            txt = (opt.text or "").strip()
            if val and txt:
                carrier_opt = opt
                break

        if carrier_opt is None:
            raise Exception("Could not find a TERM option to overwrite.")

        carrier_text = carrier_opt.text.strip()

        #overwrite option value with requested STRM
        self.driver.execute_script(
            "arguments[0].setAttribute('value', arguments[1]);",
            carrier_opt,
            strm_value,
        )

        #re-select carrier option by visible text (value now points to our STRM)
        sel = Select(self._safe_find(IDS["TERM"]))
        sel.select_by_visible_text(carrier_text)

        #trigger change event
        self.driver.execute_script(
            "arguments[0].dispatchEvent(new Event('change', {bubbles:true}));",
            self._safe_find(IDS["TERM"]),
        )

def normalize_course_code(code: str) -> str:
    # "CSC 201" -> "CSC201"
    return "".join(code.split()).upper() #Added helper 

def persist_courses_to_db(session, courses: List[Course], strm: str):
    seen = set()

    for course in courses:
        course_code_norm = normalize_course_code(course.code)  # <-- ADD

        # use normalized for catalog lookup
        existing = get_catalog_course(session, course_code_norm)  # <-- CHANGE
        if not existing:
            # build subject from normalized code
            subject = course_code_norm[:3]  # <-- CHANGE (simple + consistent)

            placeholder = {
                "__catalogCourseId": course_code_norm,  # <-- CHANGE
                "title": course.title,
                "description": "",
                "subjectCode": {"code": subject, "name": subject},
            }
            add_or_update_catalog_course(session, placeholder)

        for section in course.sections:
            key = (strm, section.class_number)

            if key in seen:
                logger.info(f"Skipping duplicate section {key}")
                continue
            seen.add(key)

            payload = section.to_dict()
            payload["strm"] = strm

            # store using normalized code so FK matches catalog table
            add_or_update_ecampus_section(session, course_code_norm, payload)  #


TERM_SEQUENCE = ["SP", "SU", "FA", "WJ"]

def next_term(term: str, year: int) -> tuple[str, int]:
    """
    Term progression used for next_sems logic.

    Order:
    SP -> SU -> FA -> WJ -> SP (next year)

    Example:
    SP 2026 -> SU 2026
    SU 2026 -> FA 2026
    FA 2026 -> WJ 2027
    WJ 2027 -> SP 2027
    """

    idx = TERM_SEQUENCE.index(term)

    #move to next term in cycle
    next_idx = (idx + 1) % len(TERM_SEQUENCE)
    next_term = TERM_SEQUENCE[next_idx]

    #winter moves to next year
    if term == "FA":
        return "WJ", year + 1 #  instead of skipping, make message aout pending info

    return next_term, year


def build_term_sequence(start_term: str, start_year: int, count: int):
    """
    Build a sequence of terms starting from a given term.

    Example:
    build_term_sequence("SP", 2026, 4)

    returns:
    [
        ("SP", 2026),
        ("SU", 2026),
        ("FA", 2026),
        ("WJ", 2027)
    ]
    """

    terms = []
    term = start_term
    year = start_year

    for _ in range(count):
        terms.append((term, year))
        term, year = next_term(term, year)

    return terms

#main 
#want next_sems later loop terms add later 

def main(term="SP", year=2022, subject="CSC", course_number="201",
         course_filter="exact", fetch_details=True, next_sems=0):

    from models.__shared__ import get_session

    # If next_sems is not given, just do one term
    if next_sems and next_sems > 0:
        term_list = build_term_sequence(term, year, next_sems)
    else:
        term_list = [(term, year)]

    for current_term, current_year in term_list:
        searches_to_run = [current_term]

        # If this is Fall, also check accelerated/online Fall
        if current_term == "FA":
            searches_to_run.append(("FA_ACCEL"))

        for term_to_run in searches_to_run:
            label = f"{term_to_run} {current_year}"
            print(f"\n=== Running eCampus scrape for {label} ===")

            scraper = PeopleSoftScraper(headless=True)

            res = scraper.search(
                term=term_to_run,
                year=current_year,
                subject=subject,
                course_number=course_number,
                course_filter=course_filter,
                fetch_details=fetch_details,
            )

            if not res:
                print(f"No eCampus results to persist for {label}.")
                continue

            strm = scraper.current_strm
            if not strm:
                raise RuntimeError(
                    f"STRM was not set for {label}; term selection probably failed."
                )

            db_session = get_session()
            try:
                persist_courses_to_db(db_session, res, strm)
            finally:
                db_session.close()


if __name__ == "__main__":
    main()





#look and see if seat and class info overall is getting scrapped
#only looks like it is picking on class time and scrapping details from that instead of getting all the class info -FIX
#double check make sure classes are not geting double scrapped
#eventually working on making tools like guess what class is next

#what to do for the week:
#DONE: checked if any duplicate in splite and everything looked good
#******next want to start looking at idea of inplement scrapper for automation to run once a day a midnight to update chatbot data consitently

    #UPDATE WITH DUPLICATES IN SCRAPPER
    #added deduplication at the database level using identifiers like course_code and class_number. 
    #tested it by running the scraper multiple times and verified with SQL queries that no duplicate records were created. 
    #The database correctly updates existing records instead of inserting new ones

##################################################################################################################################################################
#next steps: (check in w/ group see what steps to take next)
#1. Decide what terms you scrape nightly - upcoming like summer, fall 2026, spring 2027 
    #might want to add a batch scrape command (not just one class) to scrape all subjects at once needed
#2. Dockerize it
    #create a Dockerfile that installs dependencies + Chrome + chromedriver
    #runs scraper inside a container reliably 
#3. Cron schedule at midnight
    #basic system idea: @ midnight everday -> run docker -> log outputs in DB somewhere -> exit
