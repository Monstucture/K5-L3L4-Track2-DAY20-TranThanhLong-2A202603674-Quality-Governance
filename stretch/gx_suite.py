import great_expectations as gx
import pandas as pd

from lib.db import STATUSES


def check(rows):
    normalized = []
    for r in rows:
        amt = r.get("amount_vnd")
        is_int = isinstance(amt, int) and not isinstance(amt, bool)
        normalized.append({
            **r,
            "amount_is_integer": is_int,
            "amount_vnd": amt if is_int else None,
        })
    df = pd.DataFrame(normalized)

    context = gx.get_context(mode="ephemeral")
    data_source = context.data_sources.add_pandas(name="orders_pandas")
    data_asset = data_source.add_dataframe_asset(name="orders_scope")
    batch_definition = data_asset.add_batch_definition_whole_dataframe(
        name="orders_batch"
    )

    suite = gx.ExpectationSuite(name="orders_q03_q05")
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToNotBeNull(column="customer_id")
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToNotMatchRegex(
            column="customer_id", regex=r"^[ \t\r\n]*$"
        )
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToNotBeNull(column="amount_is_integer")
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToBeInSet(
            column="amount_is_integer", value_set=[True]
        )
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToNotBeNull(column="amount_vnd")
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToBeBetween(
            column="amount_vnd", min_value=0
        )
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToNotBeNull(column="status")
    )
    suite.add_expectation(
        gx.expectations.ExpectColumnValuesToBeInSet(
            column="status", value_set=sorted(STATUSES)
        )
    )
    suite.add_expectation(
        gx.expectations.ExpectCompoundColumnsToBeUnique(
            column_list=["order_id", "source_seq"]
        )
    )

    suite = context.suites.add(suite)
    validation_definition = context.validation_definitions.add(
        gx.ValidationDefinition(
            name="orders_validation",
            data=batch_definition,
            suite=suite,
        )
    )
    checkpoint = context.checkpoints.add(
        gx.Checkpoint(
            name="orders_checkpoint",
            validation_definitions=[validation_definition],
        )
    )
    result = checkpoint.run(batch_parameters={"dataframe": df})
    return bool(result.success)