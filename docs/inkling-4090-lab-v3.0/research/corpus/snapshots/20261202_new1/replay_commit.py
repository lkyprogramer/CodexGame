"""Replay the greedy accept/conv index arithmetic on symbolic rows. Python stdlib, CPU only."""
import json


def cuda_tail(old, history, channels, count):
    # Scalar index translation of astral_dsp_conv_commit, engine 43de30f (dspark.cu).
    result = []
    for channel in range(channels):
        for i in range(3):
            row = count - 3 + i
            if row >= 0:
                result.append(history[row * channels + channel])
            else:
                result.append(old[3 * channel + 3 + row])
    return result


def sequence_tail(old, rows, consumed):
    # The oracle takes a suffix independently in each channel's time series.
    return [value for ch, prior in enumerate(old)
            for value in (prior + [row[ch] for row in rows[:consumed]])[-3:]]


def main():
    cases = 0
    detections = {name: 0 for name in ("omit_anchor", "commit_all", "reverse_history")}
    for k in range(1, 8):
        for j in range(k + 1):
            p = 91
            target = list(range(200, 200 + k + 1))
            draft = target[:k]
            if j < k:
                draft[j] = -1  # Later proposals match again, but the prefix ends here.
            matched = 0
            while matched < k and draft[matched] == target[matched]:
                matched += 1
            emitted = draft[:matched] + [target[matched]]
            assert (matched, p + matched + 1, emitted) == (j, p + j + 1, target[:j + 1])
            rejected = set()
            for site, channels in enumerate((2, 5)):
                old = [[(site, ch, t) for t in (-3, -2, -1)] for ch in range(channels)]
                rows = [[(site, ch, t) for ch in range(channels)] for t in range(k + 1)]
                flat_old = [value for channel in old for value in channel]
                history = [value for row in rows for value in row]
                expected = sequence_tail(old, rows, j + 1)
                assert cuda_tail(flat_old, history, channels, matched + 1) == expected
                if cuda_tail(flat_old, history, channels, j) != expected:
                    rejected.add("omit_anchor")
                if cuda_tail(flat_old, history, channels, k + 1) != expected:
                    rejected.add("commit_all")
                if sequence_tail(old, list(reversed(rows[:j + 1])), j + 1) != expected:
                    rejected.add("reverse_history")
            for name in rejected:
                detections[name] += 1
            cases += 1
    assert cases == 35 and all(detections.values())
    print(json.dumps({"k_j_cases": cases, "site_channels": [2, 5],
                      "negative_control_cases_detected": detections}, sort_keys=True))


if __name__ == "__main__":
    main()
