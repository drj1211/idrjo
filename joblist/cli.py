"""python3 -m joblist: read the job-alert emails in Gmail and add their jobs to the Job list.

Gmail is read over IMAP with an app password (COMPANY_SITE_EMAIL and GMAIL_APP_PASSWORD in
.env), read-only: nothing is marked read, moved or sent. No job site is opened; you apply on
LinkedIn, Naukri and the other boards yourself, from the Job list in the dashboard.
"""

import argparse
import logging
from typing import List, Optional

logger = logging.getLogger("joblist")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m joblist", description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=2, help="how far back to look, in days (default 2)")
    parser.add_argument("--limit", type=int, default=None, help="most alert emails to read this run (default 25)")
    parser.add_argument("--env", metavar="PATH", help="path to a .env file")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    from common import config, llm, profile as profile_module
    from common.run import EXIT_CONFIG, EXIT_FAILED, EXIT_LOGIN, EXIT_OK, configure_logging, keep_log

    from . import mail, score as score_module

    args = parse_args(argv)
    configure_logging(args.verbose)
    try:
        settings = config.load_settings(args.env)
    except Exception as exc:
        logger.error("Could not load settings: %s", exc)
        return EXIT_CONFIG
    keep_log(settings, "joblist")
    address, _ = mail.account(settings)
    if not address:
        logger.error("Job alerts are read with a Gmail app password. Add your Gmail address (COMPANY_SITE_EMAIL) "
                     "and GMAIL_APP_PASSWORD to .env, then run this again.")
        return EXIT_CONFIG
    client = llm.build_client(settings)
    try:
        profile = profile_module.load_profile(settings)
    except Exception as exc:  # noqa: BROAD_EXCEPT_OK - the list still fills, just unscored
        logger.warning("No profile to score the jobs against (%s); they are listed without scores.", exc)
        profile = None

    def scorer(jobs):
        return score_module.score(profile, client, jobs) if profile is not None else {}

    logger.info("Reading job-alert emails in %s (last %d day%s)", address, args.days, "" if args.days == 1 else "s")
    limit = args.limit if args.limit is not None else mail.MAX_MAILS
    result = mail.collect(settings, max(1, args.days), client, max(1, limit), score=scorer)
    if result["error"]:
        logger.error(result["error"])
        return EXIT_LOGIN if "sign-in failed" in result["error"] else EXIT_FAILED
    logger.info("Job alerts: %d new email%s read, %d job%s in them, %d added to the Job list%s.",
                result["mails"], "" if result["mails"] == 1 else "s",
                result["jobs"], "" if result["jobs"] == 1 else "s", result["added"],
                " (%d scored)" % result["scored"] if result.get("scored") else "")
    if not result["mails"]:
        logger.info("No new alert emails. Turn on job alerts on the sites (with email notifications) to fill the list.")
    return EXIT_OK
