#!/usr/bin/env bash
# Pull requests of the bot labelled review:redo (its review did not finish or said hold, or it could not be put on
# top of main): closed, and the work that made it started again (run by the retry workflow). Nobody is waited for.
#
#   harvest/<cc>, hunt/<cc>, new/<cc>, missing/<cc>   harvest.yml, that mode, that country
#   epg/<cc>                                          epg_check.yml, that country
#   site/<cc>                                         site_check.yml, that country
#   status/check                                      status_check.yml
#   iptv-org-changes                                  changes.yml
#   request/<issue>                                   the last validate_issue run of that issue, run again
set -uo pipefail
failed=0
for row in $(gh pr list --label review:redo --state open --json number,headRefName \
              --jq '.[] | "\(.number):\(.headRefName)"'); do
  number=${row%%:*} branch=${row#*:}
  kind=${branch%%/*} arg=${branch#*/}
  case "$kind" in
    harvest|hunt|new|missing) start=(harvest.yml -f "mode=$kind" -f "country=$arg") ;;
    epg) start=(epg_check.yml -f "country=$arg") ;;
    site) start=(site_check.yml -f "country=$arg") ;;
    status) start=(status_check.yml) ;;
    iptv-org-changes) start=(changes.yml) ;;
    request) start=() ;;
    *) echo "#$number ($branch): unknown kind of pull request, left open"; failed=1; continue ;;
  esac
  gh pr close "$number" --delete-branch --comment "The review of this pull request did not finish (or it could not be put on top of main): closed, and the work is done again automatically." > /dev/null
  if [ "$kind" = request ]; then
    run=$(gh run list --workflow validate_issue.yml --limit 50 --json databaseId,displayTitle \
          --jq "[.[] | select(.displayTitle == \"validate #$arg\")][0].databaseId // empty")
    if [ -n "$run" ]; then gh run rerun "$run" > /dev/null && echo "#$number: request #$arg checked again (run $run)"
    else echo "#$number: no run found for request #$arg"; failed=1; fi
  else
    gh workflow run "${start[@]}" && echo "#$number ($branch): closed, ${start[*]} started again"
  fi
done
exit $failed
