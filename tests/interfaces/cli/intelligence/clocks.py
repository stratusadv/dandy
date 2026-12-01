def stepping_clock(step_seconds: float):
    """A `perf_counter` stand-in advancing by a fixed step on every call.

    Lets the escape-window tests move the clock past the double-escape window
    without ever sleeping.
    """
    current = [0.0]

    def clock() -> float:
        value = current[0]
        current[0] += step_seconds
        return value

    return clock
