from io import BytesIO


class DoclingMarkdownConverter:
    """Lazy Docling adapter for in-memory PDF and DOCX conversion."""

    def __init__(
        self,
        *,
        formula_enrichment: bool = True,
        formula_model_preset: str = "codeformulav2",
    ) -> None:
        self._converter = None
        self._formula_enrichment = formula_enrichment
        self._formula_model_preset = formula_model_preset

    def convert_to_markdown(
        self,
        *,
        filename: str,
        content: bytes,
        max_pages: int,
        max_file_size: int,
    ) -> str:
        from docling.datamodel.base_models import DocumentStream

        stream = DocumentStream(name=filename, stream=BytesIO(content))
        result = self._get_converter().convert(
            stream,
            max_num_pages=max_pages,
            max_file_size=max_file_size,
        )
        return result.document.export_to_markdown(
            page_break_placeholder="\n\n<!-- pagebreak -->\n\n"
        )

    def _get_converter(self):
        if self._converter is None:
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                CodeFormulaVlmOptions,
                PdfPipelineOptions,
            )
            from docling.document_converter import (
                DocumentConverter,
                PdfFormatOption,
            )

            pdf_options = PdfPipelineOptions(
                do_formula_enrichment=self._formula_enrichment,
            )
            if self._formula_enrichment:
                pdf_options.code_formula_options = CodeFormulaVlmOptions.from_preset(
                    self._formula_model_preset
                )
            self._converter = DocumentConverter(
                format_options={
                    InputFormat.PDF: PdfFormatOption(
                        pipeline_options=pdf_options,
                    )
                }
            )
        return self._converter
