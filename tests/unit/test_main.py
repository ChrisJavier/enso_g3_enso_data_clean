import unittest

from enso_g3_enso_data_clean.medallion.pipeline import run_pipeline


class RunPipelineTests(unittest.TestCase):
    def test_runs_steps_in_order(self) -> None:
        execution_order: list[str] = []

        def first_step() -> None:
            execution_order.append("first")

        def second_step() -> None:
            execution_order.append("second")

        run_pipeline((first_step, second_step))

        self.assertEqual(execution_order, ["first", "second"])


if __name__ == "__main__":
    unittest.main()
