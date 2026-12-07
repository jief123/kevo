"""Sample scenario program: predict y for a given x. Only the code between the EVOLVE-BLOCK markers changes."""
import math

# EVOLVE-BLOCK-START
def predict(x: float) -> float:
    # first guess: a straight line
    return 0.5 * x + 0.5
# EVOLVE-BLOCK-END


if __name__ == "__main__":
    print([round(predict(x / 2), 3) for x in range(-4, 5)])
