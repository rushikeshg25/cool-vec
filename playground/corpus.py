"""Short descriptions for a searchable fictional planetary system."""
import re
from collections import Counter

import numpy as np

WORLDS = [
    ("Nix", "Ice", "Frozen blue ice, hidden ocean and a surface of bright snow."),
    ("Tundra", "Ice", "Frozen methane snow and blue ice cliffs under a dim sun."),
    ("Cirrus", "Ice", "Pale snow clouds above an ocean of deep blue water."),
    ("Floe", "Ice", "A cracked ice shell hides a deep ocean and frozen water."),
    ("Prism", "Ice", "Bright crystal ice, silver dust and a frozen ring."),
    ("Lumen", "Ice", "Aurora lights on a frozen night of snow and ice."),
    ("Caldera", "Rock", "Hot lava flows through red volcanic rock and ash."),
    ("Ember", "Rock", "Volcanic ash and molten lava light up a hot red desert."),
    ("Rust", "Rock", "Iron dust covers a rocky red desert of deep craters."),
    ("Dune", "Rock", "A desert of golden sand and rock shaped by wind."),
    ("Basalt", "Rock", "Black volcanic rock and basalt cliffs on a dry surface."),
    ("Onyx", "Rock", "Dark crystal rock and deep craters beneath a silver moon."),
    ("Halo", "Gas", "Golden rings around a giant gas planet with swirling clouds."),
    ("Zephyr", "Gas", "Swirling wind and lightning storms on a gas giant."),
    ("Ochre", "Gas", "Golden clouds of gas and dust under a thin ring."),
    ("Vesper", "Gas", "Violet gas clouds with swirling storms and red lightning."),
    ("Typhon", "Gas", "Fierce wind and a giant storm of bright methane clouds."),
    ("Aurelia", "Gas", "Silver rings of ice around a pale gas giant."),
    ("Reef", "Life", "A warm ocean with coral reefs and lush green islands."),
    ("Fern", "Life", "Green forest canopies with rain, mist and warm air."),
    ("Moss", "Life", "A lush green forest and glowing moss after rain."),
    ("Terra", "Life", "Blue water, forests and islands on a living planet."),
    ("Delta", "Life", "Rivers of fresh water feed a green forest and deep lakes."),
    ("Lagoon", "Life", "Warm water, hidden islands and ocean reefs full of life."),
]
SKIP = set("a an and on in of with by the around above under through after".split())


def tokens(text):
    """Normalize simple plurals and omit frequent connecting words."""
    return [word[:-1] if len(word) > 4 and word.endswith("s") else word
            for word in re.findall(r"\w+", text.casefold()) if word not in SKIP]


def encode(texts):
    """Use corpus-local sublinear term frequencies with inverse document frequency."""
    counts = [Counter(tokens(t)) for t in texts]
    vocabulary = sorted(set().union(*counts))
    if not vocabulary or not all(counts):
        raise ValueError("Enter a descriptive word")
    matrix = np.array([[c[w] for w in vocabulary] for c in counts], dtype="f")
    frequency = (matrix[:-1] > 0).sum(axis=0)
    weights = np.log((len(texts)) / (frequency + 1)) + 1
    return (np.log1p(matrix) * weights).astype("f")
