"""Punto de entrada y orquestador del pipeline."""

from collections.abc import Callable, Sequence

PipelineStep = Callable[[], None]


def run_pipeline(steps: Sequence[PipelineStep]) -> None:
    """Ejecuta los pasos del pipeline en el orden indicado."""
    for step in steps:
        step()


def main() -> None:
    """Configura y ejecuta los pasos registrados del pipeline."""
    steps: tuple[PipelineStep, ...] = ()
    if not steps:
        print("No hay scripts configurados en el pipeline.")
        return

    run_pipeline(steps)


if __name__ == "__main__":
    main()
