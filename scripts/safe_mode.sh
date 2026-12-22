# Sourced by the sign-in and schedule scripts. Safe mode (SAFE_MODE in .env) is on unless it
# clearly says false, the same rule as common/safe_mode.py; a SAFE_MODE in the environment wins.
safe_mode_on() {
  safe_mode_value="${SAFE_MODE-}"
  if [ -z "${SAFE_MODE+x}" ] && [ -f "${1:-.env}" ]; then
    safe_mode_value="$(sed -n 's/^[[:space:]]*\(export[[:space:]][[:space:]]*\)\{0,1\}SAFE_MODE=//p' "${1:-.env}" | tail -n 1)"
  fi
  safe_mode_value="$(printf '%s' "$safe_mode_value" | sed 's/#.*//' | tr -d " \"'	" | tr '[:upper:]' '[:lower:]')"
  case "$safe_mode_value" in
    0|false|no|off) return 1 ;;
    *) return 0 ;;
  esac
}

# safe_mode_closes SITE [ENV_FILE]: true when safe mode is on and keeps SITE (linkedin, naukri, hirist,
# instahyre, cutshort, wellfound) closed. SAFE_MODE_SITES lists the closed sites, the same rule as
# common/safe_mode.py: missing, empty or naming none of the six, all six are closed.
safe_mode_closes() {
  safe_mode_on "${2:-.env}" || return 1
  safe_mode_sites="${SAFE_MODE_SITES-}"
  if [ -z "${SAFE_MODE_SITES+x}" ] && [ -f "${2:-.env}" ]; then
    safe_mode_sites="$(sed -n 's/^[[:space:]]*\(export[[:space:]][[:space:]]*\)\{0,1\}SAFE_MODE_SITES=//p' "${2:-.env}" | tail -n 1)"
  fi
  safe_mode_sites=" $(printf '%s' "$safe_mode_sites" | sed 's/#.*//' | tr -d "\"'" | tr '[:upper:]' '[:lower:]' | tr ',;	' '   ') "
  case "$safe_mode_sites" in
    *" linkedin "*|*" naukri "*|*" hirist "*|*" instahyre "*|*" cutshort "*|*" wellfound "*) ;;
    *) return 0 ;;
  esac
  case "$safe_mode_sites" in
    *" $1 "*) return 0 ;;
  esac
  return 1
}
