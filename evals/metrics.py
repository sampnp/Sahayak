"""Agreement statistics between two lists of 1-5 scores (for example AI vs human)."""

import numpy as np

SCORES = [1, 2, 3, 4, 5]


def exact_agreement(a: list[int], b: list[int]) -> float:
    """Share of pairs with the same score."""
    return float(np.mean(np.array(a) == np.array(b)))


def within_one(a: list[int], b: list[int]) -> float:
    """Share of pairs that differ by at most one point."""
    return float(np.mean(np.abs(np.array(a) - np.array(b)) <= 1))


def constant_baseline(human: list[int]) -> tuple[int, float, float]:
    """A fake judge that always gives the human's most common score.

    When most answers get the same score, agreement looks high even for a judge that never reads
    the answers. Real agreement only means something if it beats this.
    Returns (that score, its exact agreement, its within-one agreement).
    """
    most_common = max(SCORES, key=human.count)
    constant = [most_common] * len(human)
    return most_common, exact_agreement(constant, human), within_one(constant, human)


def confusion_matrix(a: list[int], b: list[int], scores: list[int] = SCORES) -> np.ndarray:
    """Counts: row = score in a, column = score in b."""
    matrix = np.zeros((len(scores), len(scores)))
    for x, y in zip(a, b, strict=True):
        matrix[scores.index(x), scores.index(y)] += 1
    return matrix


def weighted_kappa(a: list[int], b: list[int], scores: list[int] = SCORES) -> float:
    """Cohen's kappa with quadratic weights.

    Plain agreement can look high by luck (if both raters give mostly 3s). Kappa compares the
    observed disagreement with the disagreement expected by chance:
        kappa = 1 - (weighted observed disagreement) / (weighted chance disagreement)
    Quadratic weights: being 2 points apart counts 4 times as much as being 1 point apart.
    1 = perfect agreement, 0 = no better than chance, below 0 = worse than chance.
    Returns nan when it isn't defined (both raters always gave one and the same score).
    """
    observed = confusion_matrix(a, b, scores)
    observed /= observed.sum()
    # What we'd expect if the two raters were independent: product of their score distributions.
    expected = np.outer(observed.sum(axis=1), observed.sum(axis=0))
    k = len(scores)
    weights = np.array([[(i - j) ** 2 for j in range(k)] for i in range(k)]) / (k - 1) ** 2
    chance_disagreement = float((weights * expected).sum())
    if chance_disagreement == 0:
        return float("nan")
    return 1.0 - float((weights * observed).sum()) / chance_disagreement
