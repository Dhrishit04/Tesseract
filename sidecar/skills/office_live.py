"""Skills that work inside open Excel, Word and PowerPoint documents."""

import asyncio
from typing import Any

from automation.office_live import run
from automation.policy import load_automation_policy
from skills.skill_base import SkillBase, SkillResult

TIMEOUT_SECONDS = 60
KIND = {"type": "string", "enum": ["excel", "word", "powerpoint"], "description": "Which Office app"}
WORKBOOK = {"type": "string", "description": "Path or name of the workbook. Defaults to the active one."}
DOCUMENT = {"type": "string", "description": "Path or name of the document. Defaults to the active one."}


async def _call(operation: str, *args: Any, **kwargs: Any) -> SkillResult:
    if not load_automation_policy()["automation_enabled"]:
        return SkillResult.failure("Automation is disabled in settings")
    try:
        # A modal dialog in Office can hold a COM call forever; the chat must not wait with it.
        return SkillResult.success(await asyncio.wait_for(asyncio.to_thread(run, operation, *args, **kwargs), TIMEOUT_SECONDS))
    except TimeoutError:
        return SkillResult.failure(f"Office didn't answer within {TIMEOUT_SECONDS} seconds. A dialog may be open in it. The action may still finish once that is closed, so check before trying again.")
    except Exception as exc:
        return SkillResult.failure(str(exc))


class OfficeLiveOpenSkill(SkillBase):
    approval_title = "Open a document in Office"

    def approval_summary(self, arguments: dict) -> str:
        return f"Open {arguments.get('path') or 'a new document'} in {arguments.get('app', 'Office')}"

    @property
    def name(self) -> str:
        return "office.live_open"

    @property
    def description(self) -> str:
        return ("Open a document in Excel, Word or PowerPoint, reusing it if it is already open, with its unsaved changes. "
                "Without a path, starts a new one. Macros in opened files stay off.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"app": KIND, "path": {"type": "string"}}, "required": ["app"]}

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_open", kwargs.get("app", ""), kwargs.get("path"))


class OfficeLiveReadRangeSkill(SkillBase):
    kind = "read"

    @property
    def name(self) -> str:
        return "office.live_read_range"

    @property
    def description(self) -> str:
        return ("Read cells from a workbook already open in Excel, including unsaved changes. Without an address, reads the used range. "
                "A workbook that isn't open needs office.live_open first.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "workbook": WORKBOOK,
                "address": {"type": "string", "description": "Range such as A1:D20 or Data!A1:D20"},
                "sheet": {"type": "string"},
            },
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_read_range", kwargs.get("workbook"), kwargs.get("address"), kwargs.get("sheet"))


class OfficeLiveWriteRangeSkill(SkillBase):
    approval_title = "Write to a workbook"

    def approval_summary(self, arguments: dict) -> str:
        return f"Write {len(arguments.get('rows', []))} rows at {arguments.get('start', '')} in {arguments.get('workbook') or 'the active workbook'}, not saved yet"

    @property
    def name(self) -> str:
        return "office.live_write_range"

    @property
    def description(self) -> str:
        return "Write rows of values or formulas into a workbook open in Excel, replacing what is in those cells. A missing sheet is created. Does not save."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "workbook": WORKBOOK,
                "start": {"type": "string", "description": "Top-left cell, such as A1 or Data!A1"},
                "rows": {"type": "array", "items": {"type": "array", "items": {}}, "description": "Rows of cell values"},
                "sheet": {"type": "string"},
            },
            "required": ["start", "rows"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_write_range", kwargs.get("workbook"), kwargs.get("start", ""), kwargs.get("rows", []), kwargs.get("sheet"))


class OfficeLiveFormatRangeSkill(SkillBase):
    approval_title = "Format cells"

    def approval_summary(self, arguments: dict) -> str:
        return f"Format {arguments.get('address', '')} in {arguments.get('workbook') or 'the active workbook'}, not saved yet"

    @property
    def name(self) -> str:
        return "office.live_format_range"

    @property
    def description(self) -> str:
        return "Format cells in a workbook open in Excel. Does not save."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "workbook": WORKBOOK,
                "address": {"type": "string", "description": "Range such as A1:D1 or Data!A1:D1"},
                "sheet": {"type": "string"},
                "settings": {
                    "type": "object",
                    "description": "Any of these. Colours are written like #1F4E79.",
                    "properties": {
                        "bold": {"type": "boolean"},
                        "italic": {"type": "boolean"},
                        "underline": {"type": "boolean"},
                        "size": {"type": "number"},
                        "font": {"type": "string"},
                        "color": {"type": "string"},
                        "fill": {"type": "string", "description": "Cell background"},
                        "number_format": {"type": "string", "description": "Excel format, such as #,##0.00 or 0%"},
                        "align": {"type": "string", "enum": ["left", "center", "right"]},
                        "autofit": {"type": "boolean", "description": "Fit column widths to their contents"},
                    },
                },
            },
            "required": ["address", "settings"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_format_range", kwargs.get("workbook"), kwargs.get("address", ""), kwargs.get("settings", {}), kwargs.get("sheet"))


class OfficeLiveCreateChartSkill(SkillBase):
    approval_title = "Add a chart"

    def approval_summary(self, arguments: dict) -> str:
        return f"Add a {arguments.get('chart_type', 'column')} chart of {arguments.get('source', '')} to {arguments.get('workbook') or 'the active workbook'}, not saved yet"

    @property
    def name(self) -> str:
        return "office.live_create_chart"

    @property
    def description(self) -> str:
        return "Add a chart of a range to its sheet, beside the data, in a workbook open in Excel. Does not save."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "workbook": WORKBOOK,
                "source": {"type": "string", "description": "Range with its header row, such as Data!A1:B13"},
                "chart_type": {"type": "string", "enum": ["column", "bar", "line", "pie", "area", "scatter"]},
                "title": {"type": "string"},
            },
            "required": ["source"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_create_chart", kwargs.get("workbook"), kwargs.get("source", ""), kwargs.get("chart_type", "column"), kwargs.get("title"))


class OfficeLiveCreatePivotSkill(SkillBase):
    approval_title = "Build a PivotTable"

    def approval_summary(self, arguments: dict) -> str:
        fields = ", ".join([*arguments.get("rows", []), *arguments.get("columns", [])])
        return f"Add a PivotTable by {fields} to {arguments.get('workbook') or 'the active workbook'}, not saved yet"

    @property
    def name(self) -> str:
        return "office.live_create_pivot"

    @property
    def description(self) -> str:
        return "Build a real Excel PivotTable from a range with a header row, in a workbook open in Excel. Does not save."

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "workbook": WORKBOOK,
                "source": {"type": "string", "description": "Range with its header row, such as Data!A1:F200"},
                "destination": {"type": "string", "description": "Top-left cell for the table (default Pivot!A3). A missing sheet is created."},
                "rows": {"type": "array", "items": {"type": "string"}, "description": "Header names for row fields"},
                "columns": {"type": "array", "items": {"type": "string"}, "description": "Header names for column fields"},
                "values": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"field": {"type": "string"}, "function": {"type": "string", "enum": ["sum", "count", "average", "max", "min"]}},
                        "required": ["field", "function"],
                    },
                },
            },
            "required": ["source", "values"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_create_pivot", kwargs.get("workbook"), kwargs.get("source", ""), kwargs.get("destination", "Pivot!A3"),
                           kwargs.get("rows", []), kwargs.get("columns", []), kwargs.get("values", []))


class OfficeLiveSaveSkill(SkillBase):
    approval_title = "Save a document"

    def approval_summary(self, arguments: dict) -> str:
        return f"Save {arguments.get('document') or 'the active document'}" + (f" as {arguments['path']}" if arguments.get("path") else "")

    @property
    def name(self) -> str:
        return "office.live_save"

    @property
    def description(self) -> str:
        return "Save a document open in Excel, Word or PowerPoint. Give a path for a document that has never been saved."

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"app": KIND, "document": DOCUMENT, "path": {"type": "string"}}, "required": ["app"]}

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_save", kwargs.get("app", ""), kwargs.get("document"), kwargs.get("path"))


class OfficeLiveReadSkill(SkillBase):
    kind = "read"

    @property
    def name(self) -> str:
        return "office.live_read"

    @property
    def description(self) -> str:
        return ("Read the text of a document already open in Word or the slides open in PowerPoint, including unsaved changes. "
                "One that isn't open needs office.live_open first.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {"type": "object", "properties": {"app": {**KIND, "enum": ["word", "powerpoint"]}, "document": DOCUMENT}, "required": ["app"]}

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_read", kwargs.get("app", ""), kwargs.get("document"))


class OfficeLiveEditSkill(SkillBase):
    approval_title = "Edit a document in Office"

    def approval_summary(self, arguments: dict) -> str:
        return f"Make {len(arguments.get('edits', []))} edits in {arguments.get('document') or 'the active document'}, not saved yet"

    @property
    def name(self) -> str:
        return "office.live_edit"

    @property
    def description(self) -> str:
        return ("Edit a document open in Word or PowerPoint. Does not save. Word edits: {action: insert, text, where: start or end}; "
                "{action: replace, find, replace} for text of any length; {action: table, rows}; and {action: format, find, bold, italic, underline, "
                "size, font, color: #1F4E79, align: left, center, right or justify, style: a Word style name}, where without find it covers the whole document. "
                "PowerPoint edits: {action: add_slide, title, body}, {action: set_text, slide, shape, text} and {action: delete_slide, slide}.")

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {"app": {**KIND, "enum": ["word", "powerpoint"]}, "document": DOCUMENT, "edits": {"type": "array", "items": {"type": "object"}}},
            "required": ["app", "edits"],
        }

    async def execute(self, **kwargs: Any) -> SkillResult:
        return await _call("live_edit", kwargs.get("app", ""), kwargs.get("document"), kwargs.get("edits", []))
