"""Built-in certified multi-element stock solution presets (StandardMix catalog)."""

from typing import Dict, Optional

from ..models import StandardMix

BUILTIN_STANDARD_MIXES: Dict[str, StandardMix] = {
    "Merck_Certipur_VI": StandardMix(
        name="Merck_Certipur_VI",
        stock_concentrations={
            "Ag": 10.0,
            "Al": 10.0,
            "As": 100.0,
            "B": 100.0,
            "Ba": 10.0,
            "Be": 10.0,
            "Bi": 10.0,
            "Ca": 1000.0,
            "Cd": 10.0,
            "Co": 10.0,
            "Cr": 10.0,
            "Cu": 10.0,
            "Fe": 100.0,
            "Ga": 10.0,
            "K": 1000.0,
            "Li": 10.0,
            "Mg": 1000.0,
            "Mn": 10.0,
            "Mo": 10.0,
            "Na": 1000.0,
            "Ni": 10.0,
            "Pb": 10.0,
            "Rb": 10.0,
            "Se": 100.0,
            "Sr": 10.0,
            "Te": 10.0,
            "Tl": 10.0,
            "U": 10.0,
            "V": 10.0,
            "Zn": 100.0,
        },
        reference_element="Cr",
    ),
    "EPA_200_8_Mix_10ppm": StandardMix(
        name="EPA_200_8_Mix_10ppm",
        stock_concentrations={
            "Ag": 10.0,
            "Al": 10.0,
            "As": 10.0,
            "Ba": 10.0,
            "Be": 10.0,
            "Cd": 10.0,
            "Co": 10.0,
            "Cr": 10.0,
            "Cu": 10.0,
            "Fe": 10.0,
            "Mn": 10.0,
            "Mo": 10.0,
            "Ni": 10.0,
            "Pb": 10.0,
            "Sb": 10.0,
            "Se": 10.0,
            "Tl": 10.0,
            "U": 10.0,
            "V": 10.0,
            "Zn": 10.0,
        },
        reference_element="Cr",
    ),
    "Major_Cations_1000ppm": StandardMix(
        name="Major_Cations_1000ppm",
        stock_concentrations={
            "Na": 1000.0,
            "Mg": 1000.0,
            "K": 1000.0,
            "Ca": 1000.0,
        },
        reference_element="Na",
    ),
}


def get_standard_mix(
    name: str,
    custom_mixes: Optional[Dict[str, StandardMix]] = None,
) -> Optional[StandardMix]:
    """Case-insensitive lookup checking ``custom_mixes`` first, then ``BUILTIN_STANDARD_MIXES``."""
    target = name.strip().lower()
    if not target:
        return None
    if custom_mixes:
        for k, mix in custom_mixes.items():
            if k.strip().lower() == target or mix.name.strip().lower() == target:
                return mix
    for k, mix in BUILTIN_STANDARD_MIXES.items():
        if k.strip().lower() == target or mix.name.strip().lower() == target:
            return mix
    return None
