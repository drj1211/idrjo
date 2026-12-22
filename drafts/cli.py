"""`python3 -m drafts` - profile text to paste by hand on Naukri and LinkedIn.

    python3 -m drafts [--only naukri|linkedin] [--fresh] [--env PATH] [-v]

Nothing here opens a browser or a website: the text is written from the resume and the
profile facts into user/drafts/ (profiles.json for the dashboard, naukri.md and
linkedin.md to read), and you paste it into your profiles yourself.

Exit codes: 0 written, 1 no resume or profile facts to write from, 3 nothing could be written.
"""

import argparse
import logging
import sys
from typing import List, Optional

from common.run import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, configure_logging, keep_log

from . import profiles

logger = logging.getLogger(__name__)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m drafts", description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=profiles.PARTS,
                        help="write this part again and keep the other as saved")
    parser.add_argument("--fresh", action="store_true",
                        help="ask the AI for new wording even if the resume and facts did not change")
    parser.add_argument("--env", metavar="PATH", help="path to a .env file")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    configure_logging(args.verbose)
    from common import config
    from common.profile import load_profile

    try:
        settings = config.load_settings(args.env)
    except Exception as exc:
        logger.error("Could not load settings: %s", exc)
        return EXIT_CONFIG
    keep_log(settings, "drafts")
    try:
        profile = load_profile(settings)
    except Exception as exc:
        logger.error("No resume or profile facts to write the drafts from: %s", exc)
        return EXIT_CONFIG
    if not profile.resume_text.strip():
        logger.error("The resume has no text to write the drafts from; set RESUME_PATH in .env to your resume.")
        return EXIT_CONFIG
    try:
        data = profiles.make(settings, profile, only=args.only, fresh=args.fresh)
    except OSError as exc:
        logger.error("Could not write the drafts to %s: %s", profiles.folder(settings), exc)
        return EXIT_FAILED
    written = [profiles.SITE_NAMES[name] for name in profiles.PARTS if args.only in (None, name)]
    logger.info("%s draft%s written%s: %s (and naukri.md, linkedin.md). Paste them into your profiles yourself.",
                " and ".join(written), "s" if len(written) > 1 else "",
                "" if data.get("ai") else " (part without the AI: see its notes)", profiles.path(settings))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
