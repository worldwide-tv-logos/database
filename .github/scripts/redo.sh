#!/usr/bin/env bash
# Pull requests of the bot labelled review:redo (its review did not finish or said hold, or it could not be put on
# top of main): closed, and the work that made it started again (run by the retry workflow). Nobody is waited for.
#
#   harvest/<cc>, hunt/<cc>, new/<cc>, missing/<cc>   harvest.yml, that mode, those countries
#   epg/<cc>                                          epg_check.yml, those countries
#   site/<cc>                                         site_check.yml, those countries
#   status/check                                      status_check.yml
#   iptv-org-changes                                  changes.yml
#   request/<issue>                                   the last validate_issue run of that issue, run again
#
# One start per workflow and mode, with every country in it: GitHub keeps one waiting run per concurrency group, so a
# second start would cancel the first.
set -uo pipefail
failed=0
declare -A countries=()
for row in $(gh pr list --label review:redo --state open --json number,headRefName \
              --jq '.[] | "\(.number):\(.headRefName)"'); do
  number=${row%%:*} branch=${row#*:}
  kind=${branch%%/*} arg=${branch#*/}
  case "$kind" in
    harvest|hunt|new|missing) key="harvest.yml mode=$kind" ;;
    epg) key="epg_check.yml" ;;
    site) key="site_check.yml" ;;
    status) key="status_check.yml"; arg="" ;;
    iptv-org-changes) key="changes.yml"; arg="" ;;
    request) key="" ;;
    *) echo "#$number ($branch): unknown kind of pull request, left open"; failed=1; continue ;;
  esac
  gh pr close "$number" --delete-branch --comment "The review of this pull request did not finish (or it could not be put on top of main): closed, and the work is done again automatically." > /dev/null
  if [ "$kind" = request ]; then
    run=$(gh run list --workflow validate_issue.yml --limit 50 --json databaseId,displayTitle \
          --jq "[.[] | select(.displayTitle == \"validate #$arg\")][0].databaseId // empty")
    if [ -n "$run" ]; then gh run rerun "$run" > /dev/null && echo "#$number: request #$arg checked again (run $run)"
    else echo "#$number: no run found for request #$arg"; failed=1; fi
  else
    countries[$key]="${countries[$key]:-} $arg"
    echo "#$number ($branch): closed"
  fi
done
for key in "${!countries[@]}"; do
  workflow=${key%% *} mode=""
  [ "$key" != "$workflow" ] && mode=${key#* }
  args=()
  [ -n "$mode" ] && args+=(-f "$mode")
  list=$(echo ${countries[$key]})                    # trimmed, space separated
  [ -n "$list" ] && args+=(-f "country=$list")
  gh workflow run "$workflow" "${args[@]}" && echo "$workflow ${args[*]}: started again" || failed=1
done
exit $failed
