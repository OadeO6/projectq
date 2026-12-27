#!/bin/bash
# Runs everything the reference needs, one engine process at a time. It stands in the folder of the reference:
#   fast      the fast set
#   again     some of it a second time, to see whether the engine repeats itself -> results-again/
#   census-N  the recordings of the checkpoints, with the main model's output saved before, in parts
# What is done is not done again. A recording is given up after three tries, one that ends the engine itself (out of
# memory) too, and holds up nothing: the last line of logs/queue.log names it. To try it again, take its lines out of
# crashes.txt.
#
# In the background: setsid nohup ./queue.sh > /dev/null 2>&1 &
# To stop: `touch stop` (ends after the part under way), or kill $(cat logs/current.pid) (ends now; nothing is lost
# but the recording under way). To go on: rm -f stop, and start it again.
cd "$(dirname "$0")" || exit 1
exec 9> logs/queue.lock # held by the engine as well: one that was left behind is noticed too
flock --nonblock 9 || { echo "a queue, or an engine it started, is at work here" >&2; exit 1; }

say() { echo "$(date -u +%FT%TZ) $*" >> logs/queue.log; }
end() { say "ENDED$*"; exit 1; }
failed=""
run() { # NAME LIST [options of run_engine1.py]
    local name=$1 code
    shift
    [ ! -e stop ] || end ": the file 'stop' is there"
    say "begins: $name"
    while :; do
        nice -n 19 ionice -c3 python3 run_watched.py . "$@" >> "logs/$name.log" 2>&1 < /dev/null &
        echo $! > logs/current.pid
        wait $!
        code=$?
        case $code in
            0) say "done: $name"; return ;;
            3) failed+="${failed:+; }$name: $(sed -n 's/^NOT DONE: //p' "logs/$name.log" | tail -n 1)"
               say "done, but for some: $name"; return ;;
            143) rm -rf under-way; end ": $name, stopped with kill" ;; # not the recording's fault
        esac
        # Killed (above 128) while it was at a recording: try again. Anything else would only happen again.
        [ $code -gt 128 ] && [ -e under-way/name ] || end ": $name, with $code: logs/$name.log"
        say "$name: the engine ended with $code at $(cat under-way/name), and is started again"
    done
}

run fast fast_set.tsv
run again again.tsv --results results-again
for part in census-?.tsv; do
    run "${part%.tsv}" "$part" --logprobs /home/ubuntu/quran_exp_r25/census/lp
done
[ -z "$failed" ] || end ", all but these are done: $failed"
say "ALL DONE"
