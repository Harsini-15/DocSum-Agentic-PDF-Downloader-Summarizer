"""Human-written reference summary drafts for the 10 CCAC OGMP Technical Guidance PDFs."""

from __future__ import annotations

CCAC_REFERENCE_SUMMARIES: dict[str, str] = {
    "2017_OGMP-TGD1-Pneumatic-controls-and-pumps_CCAC.pdf": (
        "CCAC Oil and Gas Methane Partnership provides technical guidance to Partners on natural gas-driven "
        "pneumatic controllers and chemical injection pumps configured across three basic designs. Partners can "
        "achieve a significant reduction in methane emissions from high-bleed pneumatic devices by converting to "
        "instrument air, solar electric pumps, or low-bleed and zero-bleed controllers, and by quantifying emissions "
        "using component factors or direct measurement."
    ),
    "2017_OGMP-TGD2-Fugitives_CCAC.pdf": (
        "Methane leaks are typically caused by poor construction, corrosion, or wear of mechanical joints, seals, "
        "valves, flanges, and rotating surfaces across onshore, offshore, and remote oil and gas operations. "
        "Partners can quantify and mitigate fugitive emissions through Leak Detection and Repair (LDAR) surveys "
        "using Optical Gas Imaging (OGI) cameras, Method 21 analyzers, and component emission factors."
    ),
    "2017_OGMP-TGD3-Centrifugal-Compressors_CCAC.pdf": (
        "Centrifugal compressors use wet oil seals on rotating shafts to prevent high-pressure natural gas from "
        "escaping the compressor casing, with unmitigated wet seal degassing emitting an average of 1.35 scm/minute "
        "(47.7 scf/minute) per compressor. Partners can reduce methane emissions by 95 percent by recovering "
        "degassing emissions to fuel, flare, or vapor recovery, or by retrofitting to dry gas seals."
    ),
    "2017_OGMP-TGD4-Reciprocating-Compressors_CCAC.pdf": (
        "Reciprocating compressors operate across onshore and offshore oil and gas facilities, where piston rod "
        "packing systems typically emit the highest volume of gas and leak rates increase as packing rings and "
        "piston rods wear over time. Quantification relies on direct vent flow measurement or operating correlations, "
        "while mitigation replaces worn packing rings and routes packing vent gas to capture or combustion."
    ),
    "2017_OGMP-TGD5-Glycol-Dehydrators_CCAC.pdf": (
        "Glycol dehydrators have configurations that directly affect methane emission levels based on the rich "
        "glycol circulation rate and stripping gas injected into the regenerator. Optimizing glycol circulation rate "
        "and stripping gas flow rate, installing flash tank separators, and replacing gas-assisted pumps with "
        "electric pumps achieve substantial methane reductions with rapid economic payback."
    ),
    "2017_OGMP-TGD6-Storage-Tanks_CCAC.pdf": (
        "Methane emissions from hydrocarbon liquid storage tanks are a combination of flash, working, and standing "
        "losses. Partners can reduce methane emissions from a storage tank by 95 percent using vapor recovery units, "
        "achieve 98 percent reduction by routing storage tank vapors to a flare, or use stabilization towers to "
        "reduce crude oil vapor pressure below atmospheric pressure."
    ),
    "2017_OGMP-TGD7-Liquids-unloading_CCAC.pdf": (
        "Liquids unloading is a core source of methane emissions from oil and natural gas production operations "
        "when gas wells must unload accumulated liquids so gas production is not inhibited. Partners identify each "
        "well configuration, quantify venting volumes, and apply mitigated methods such as plunger lifts, velocity "
        "strings, foaming agents, or pumps to keep gas routed to the sales line."
    ),
    "2017_OGMP-TGD8-Well-completions_CCAC.pdf": (
        "Well venting and flaring during flowback well completion for hydraulically fractured wells releases methane "
        "before commercial sales begin. Direct measurement provides the most accurate method for quantifying methane "
        "emissions from venting, and the primary mitigation option is to conduct reduced emission (green) completions "
        "using specialty flowback separation equipment or flaring non-recoverable gas."
    ),
    "2017_OGMP-TGD9-Casinghead-venting_CCAC.pdf": (
        "Casinghead gas venting is a core source of methane emissions from oil and natural gas production "
        "operations when Partners remove casinghead gas pressure build-up in a well annular space to maintain "
        "production. OGMP recommends quantifying unmitigated venting using direct measurement or engineering "
        "calculation, and mitigating emissions via compressors, vapor recovery units, or flares."
    ),
    "2017_OGMP-Appendix-A_CCAC.pdf": (
        "Appendix A describes methane emissions detection and measurement equipment to help oil and natural gas "
        "companies identify, screen, and quantify methane emissions across the nine core sources. It compares "
        "screening and mass measurement tools—including OGI cameras, portable hydrocarbon analyzers, high-volume "
        "samplers, and bagging—alongside equilibrium models and emission factors."
    ),
}
