"""Evaluation of de-identification systems: harder synthetic data, metrics, baselines.

    from mdp.evaluation import generate_corpus, evaluate_system
"""

from .metrics import Gold, Pred, evaluate_system, summarise_errors
from .synth import SPLITS, generate_corpus, load_split, write_corpus

__all__ = ["Gold", "Pred", "evaluate_system", "summarise_errors", "SPLITS",
           "generate_corpus", "load_split", "write_corpus"]
