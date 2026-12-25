"""
SoftMax Pro .sda overview
=========================

Read a native SoftMax Pro ``.sda`` file (``ProtocolAndData``) with
``SoftMaxPro_Project.from_file``, print a summary of its experiments, cuvette
sets, reduction groups and template samples, and plot the selected (or first)
cuvette set --- optionally restricted to one template sample --- saving the
figure as a PNG.

Usage::

    # Summarise the file and plot the first cuvette set
    python examples/softmax_pro/cuvette/sda_overview.py /path/to/data.sda

    # Plot one cuvette set, Raw-Ref (OD by default)
    python examples/softmax_pro/cuvette/sda_overview.py /path/to/data.sda \\
        --cuvette-set enzyme-pre/capped

    # Only the cuvettes assigned to template sample "pre", Ref track, Transmission (%)
    python examples/softmax_pro/cuvette/sda_overview.py /path/to/data.sda \\
        --cuvette-set enzyme-pre/capped --sample pre --section Ref --mode Transmission

    # Custom output path (default: <script dir>/sda_overview.png)
    python examples/softmax_pro/cuvette/sda_overview.py /path/to/data.sda -o /tmp/overview.png
"""

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from dvrazer.instruments.MolecularDevices.softmax_pro import (  # noqa: E402
    SoftMaxPro_Project,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Summarise a SoftMax Pro .sda file and plot a cuvette set",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "sda",
        type=str,
        help="Path to the SoftMax Pro .sda file",
    )
    parser.add_argument(
        "--cuvette-set",
        type=str,
        default=None,
        help="Canonical name of the cuvette set to plot (e.g. 'enzyme-pre/capped'); "
        "default: the first cuvette set",
    )
    parser.add_argument(
        "--sample",
        type=str,
        default=None,
        help="Template sample name to restrict the cuvette set to (e.g. 'pre'); "
        "default: all cuvettes in the set",
    )
    parser.add_argument(
        "-s",
        "--section",
        default="Raw-Ref",
        choices=["Raw-Ref", "Raw", "Ref"],
        help="Track to plot: Raw-Ref (raw - ref), Raw or Ref (default: Raw-Ref)",
    )
    parser.add_argument(
        "-m",
        "--mode",
        default="OD",
        choices=["OD", "Transmission"],
        help="Value mode: OD (absorbance) or Transmission (%%) (default: OD)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Output PNG path (default: <script dir>/sda_overview.png)",
    )
    return parser.parse_args(argv)


def print_summary(project: SoftMaxPro_Project) -> None:
    """Print experiments, cuvette sets, groups and template samples."""
    print(f"Document: {project.project_metadata.get('document_name', '<unknown>')}")
    print(f"Source format: {project.project_metadata.get('source_format')}")
    print(f"Experiments ({len(project.experiments)}): {project.experiments}")
    print(f"Blocks ({len(project.blocks)}): {project.block_names}")
    print(f"Notes: {len(project.notes)}")

    print(f"\nCuvette sets ({len(project.cuvette_sets)}):")
    for cuvette_set in project.cuvette_sets:
        metadata = cuvette_set.metadata
        print(
            f"  {cuvette_set.name}: cuvettes={list(cuvette_set.well_names)} "
            f"section={cuvette_set.section} mode={cuvette_set.mode} "
            f"read_mode={metadata.get('read_mode')} "
            f"wavelength={metadata.get('wavelength_min')}-"
            f"{metadata.get('wavelength_max')} nm"
        )
        if cuvette_set.samples:
            print(f"    template samples: {cuvette_set.samples}")

    print(f"\nGroups ({len(project.groups)}):")
    for group in project.groups:
        print(
            f"  {group.name}: group_type={group.metadata.get('group_type')} "
            f"rows={len(group.data)} columns={len(group.columns)}"
        )

    print("\nTemplate samples per cuvette set:")
    for cuvette_set in project.cuvette_sets:
        if cuvette_set.samples:
            print(f"  {cuvette_set.name}: {sorted(cuvette_set.samples)}")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)

    sda_path = Path(args.sda)
    if not sda_path.exists():
        print(f"Error: file not found: {sda_path}")
        sys.exit(1)

    print(f"Reading: {sda_path}")
    project = SoftMaxPro_Project.from_file(
        sda_path,
        section=args.section,
        mode=args.mode,
    )
    print_summary(project)

    if not project.cuvette_sets:
        print("\nNo cuvette sets found in this file; nothing to plot.")
        return

    cuvette_set = project.cuvette_sets[0]
    if args.cuvette_set is not None:
        try:
            cuvette_set = project.cuvette_set(args.cuvette_set)
        except KeyError:
            print(f"Error: cuvette set {args.cuvette_set!r} not found.")
            print(f"Available cuvette sets: {project.cuvette_set_names}")
            sys.exit(1)

    if args.sample is not None:
        try:
            cuvette_set = cuvette_set.sample(args.sample)
        except KeyError as error:
            print(f"Error: {error.args[0]}")
            sys.exit(1)

    print(
        f"\nPlotting: {cuvette_set.name} cuvettes={list(cuvette_set.well_names)} "
        f"section={cuvette_set.section} mode={cuvette_set.mode}"
    )
    cuvette_set.set_default_annotations()
    fig, ax = cuvette_set.plot(mode=0)

    if args.output:
        output_path = Path(args.output)
    else:
        output_path = Path(__file__).resolve().parent / "sda_overview.png"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
