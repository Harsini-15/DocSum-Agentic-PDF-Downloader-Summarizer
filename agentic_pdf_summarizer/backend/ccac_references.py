"""Human-written reference summary drafts for the 10 CCAC OGMP Technical Guidance PDFs."""

from __future__ import annotations

CCAC_REFERENCE_SUMMARIES: dict[str, str] = {
    "2017_OGMP-TGD1-Pneumatic-controls-and-pumps_CCAC.pdf": (
        "Technical Guidance Document Number 1 addresses methane emissions from natural gas-driven pneumatic "
        "controllers and chemical injection pumps used across oil and gas production facilities where grid "
        "electricity is unavailable. Pneumatic pumps inject methanol or chemicals using pressurized supply gas "
        "that vents with each diaphragm stroke, while gas-actuated controllers bleed gas continuously or "
        "intermittently during normal operation. Quantification progresses from component emission factors to "
        "controller and pump counts and direct flow measurement. Established mitigation options include converting "
        "to instrument air or solar/electric actuators, routing exhaust gas to vapor recovery, and replacing "
        "high-bleed devices with low-bleed or zero-bleed controllers."
    ),
    "2017_OGMP-TGD2-Fugitives_CCAC.pdf": (
        "Technical Guidance Document Number 2 covers methane leaks from process equipment and piping components "
        "across production, gathering, and processing facilities, including pumps, valves, flanges, connectors, "
        "sampling connections, and compressor fittings caused by gasket wear, vibration, or seal degradation. "
        "The document outlines detection and quantification methods ranging from component-count emission factors "
        "to regular Leak Detection and Repair (LDAR) surveys using Optical Gas Imaging (OGI) cameras, Method 21 "
        "analyzers, and high-flow sampling or bagging. Timely repair of identified leakers under a structured "
        "LDAR program serves as the primary mitigation pathway."
    ),
    "2017_OGMP-TGD3-Centrifugal-Compressors_CCAC.pdf": (
        "Technical Guidance Document Number 3 examines methane emissions from centrifugal compressors equipped "
        "with wet oil seals. While the pressurized seal oil film prevents direct atmospheric leakage along the "
        "shaft, high-pressure gas becomes entrained in the inboard seal oil and is released when the oil is "
        "degassed in a seal oil reservoir or degassing drum. Quantification combines engineering estimates with "
        "direct measurement of degassing vent streams. Mitigation options include routing degassing vents to "
        "fuel gas, vapor recovery units, or enclosed flares, or retrofitting compressors from wet seals to "
        "mechanical dry gas seals."
    ),
    "2017_OGMP-TGD4-Reciprocating-Compressors_CCAC.pdf": (
        "Technical Guidance Document Number 4 provides quantification and mitigation guidance for methane venting "
        "from reciprocating compressor rod packing systems and distance pieces. Rod packing rings seal against "
        "the reciprocating piston rod under cylinder pressure, but normal wear on rings and rod shafts allows "
        "gas to slip past the packing cups with each stroke. Emissions are quantified via direct vent flow "
        "measurement or compressor operating parameter correlations. Mitigation relies on periodic rod packing "
        "ring replacement based on condition monitoring or elapsed run hours, alongside routing packing vent gas "
        "to capture or combustion systems."
    ),
    "2017_OGMP-TGD5-Glycol-Dehydrators_CCAC.pdf": (
        "Technical Guidance Document Number 5 covers methane emissions from triethylene glycol (TEG) dehydration "
        "units used to remove water from natural gas. Rich glycol absorbs methane and light hydrocarbons in the "
        "absorber and releases them in the regenerator still column, amplified when gas-assisted energy-exchange "
        "pumps or stripping gas are used. Emissions can be quantified via simulation models such as GlyCalc or "
        "direct measurement. Mitigation options include installing flash tank separators ahead of the regenerator "
        "that capture roughly 90 percent of entrained methane, replacing gas-assist pumps with electric pumps, "
        "eliminating stripping gas, and routing vapors to fuel or flare."
    ),
    "2017_OGMP-TGD6-Storage-Tanks_CCAC.pdf": (
        "Technical Guidance Document Number 6 addresses methane venting from unstabilized hydrocarbon liquid "
        "storage tanks receiving pressurized oil or condensate from upstream separators. Large pressure drops "
        "across separator-to-tank dump lines and lighter crude API gravities drive significant flashing losses "
        "in addition to working and standing breathing losses. Quantification uses pressurized liquid sampling, "
        "equilibrium process simulation models such as E&P Tank or Vasquez-Beggs correlations, or direct vent "
        "measurement. Mitigation controls include vapor recovery units (VRUs), enclosed combustors or flares, "
        "and maintaining thief hatches and pressure-vacuum valves leak-tight."
    ),
    "2017_OGMP-TGD7-Liquids-unloading_CCAC.pdf": (
        "Technical Guidance Document Number 7 focuses on methane emissions released when liquid accumulation in "
        "gas wellbores reduces gas velocity and wells undergo manual unloading via atmospheric venting. Venting "
        "volumes are quantified from shut-in pressure, wellbore geometry, event duration, or direct flow "
        "measurement. Established mitigation techniques replace manual atmospheric blowdowns with plunger lifts, "
        "velocity strings, foaming agents, beam or electric submersible pumps, gas lift, or wellhead compression "
        "to continuously remove fluids while keeping production routed to the sales line."
    ),
    "2017_OGMP-TGD8-Well-completions_CCAC.pdf": (
        "Technical Guidance Document Number 8 covers methane venting and flaring during flowback well completions "
        "of hydraulically fractured gas wells, when injected water, proppant, and reservoir gas are expelled "
        "before commercial sales begin. Quantification estimates flowback gas volumes from metered production, "
        "engineering calculations, or completion duration measurements. Mitigation prioritizes Reduced Emissions "
        "Completions (green completions) using portable separation equipment to capture gas for sales or on-site "
        "fuel, or routing non-recoverable gas to a properly operated completion flare rather than atmospheric venting."
    ),
    "2017_OGMP-TGD9-Casinghead-venting_CCAC.pdf": (
        "Technical Guidance Document Number 9 details methodologies for quantifying and mitigating casinghead gas "
        "vented directly to the atmosphere from oil well annuli either continuously or periodically to relieve "
        "casing pressure. Unmitigated atmospheric venting is quantified using direct gas flow metering or gas-oil "
        "ratio engineering estimates. A well is considered mitigated when casinghead gas is captured via a "
        "wellhead compressor or vapor recovery unit (VRU) for sales or on-site fuel, routed to vapor-recovered "
        "tanks, or destroyed via a properly operating flare."
    ),
    "2017_OGMP-Appendix-A_CCAC.pdf": (
        "Appendix A guides OGMP Partners in conducting Emissions Surveys across the nine core methane sources "
        "and selecting appropriate detection and quantification methods. It describes survey screening versus "
        "measurement approaches and outlines acceptable estimation methods progressing from equilibrium models like "
        "E&P Tank and GlyCalc, to process simulation software such as Aspen HYSYS, to source-specific emission "
        "factors. It also summarizes screening and mass quantification instruments including OGI cameras, portable "
        "hydrocarbon analyzers, high-volume samplers, and bagging techniques."
    ),
}
