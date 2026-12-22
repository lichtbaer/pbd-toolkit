"""File processors for extracting text from different file formats."""

from pbd_toolkit.file_processors.base_processor import (
    BaseFileProcessor,
    CorruptedFileError,
    FileProcessingError,
    PasswordProtectedError,
    UnsupportedFormatError,
    decode_with_fallback,
    read_text_with_fallback,
)
from pbd_toolkit.file_processors.csv_processor import CsvProcessor
from pbd_toolkit.file_processors.docx_processor import DocxProcessor
from pbd_toolkit.file_processors.eml_processor import EmlProcessor
from pbd_toolkit.file_processors.html_processor import HtmlProcessor
from pbd_toolkit.file_processors.ical_processor import IcalProcessor
from pbd_toolkit.file_processors.image_processor import ImageProcessor
from pbd_toolkit.file_processors.json_processor import JsonProcessor
from pbd_toolkit.file_processors.markdown_processor import MarkdownProcessor
from pbd_toolkit.file_processors.mbox_processor import MboxProcessor
from pbd_toolkit.file_processors.msg_processor import MsgProcessor
from pbd_toolkit.file_processors.ods_processor import OdsProcessor
from pbd_toolkit.file_processors.odt_processor import OdtProcessor
from pbd_toolkit.file_processors.pdf_processor import PdfProcessor
from pbd_toolkit.file_processors.pptx_processor import PptProcessor, PptxProcessor
from pbd_toolkit.file_processors.properties_processor import PropertiesProcessor
from pbd_toolkit.file_processors.registry import FileProcessorRegistry
from pbd_toolkit.file_processors.rtf_processor import RtfProcessor
from pbd_toolkit.file_processors.sqlite_processor import SqliteProcessor
from pbd_toolkit.file_processors.text_processor import TextProcessor
from pbd_toolkit.file_processors.vcf_processor import VcfProcessor
from pbd_toolkit.file_processors.xlsx_processor import XlsProcessor, XlsxProcessor
from pbd_toolkit.file_processors.xml_processor import XmlProcessor
from pbd_toolkit.file_processors.yaml_processor import YamlProcessor
from pbd_toolkit.file_processors.zip_processor import ZipProcessor

__all__ = [
    "BaseFileProcessor",
    "FileProcessingError",
    "CorruptedFileError",
    "PasswordProtectedError",
    "UnsupportedFormatError",
    "decode_with_fallback",
    "read_text_with_fallback",
    "FileProcessorRegistry",
    "PdfProcessor",
    "DocxProcessor",
    "HtmlProcessor",
    "TextProcessor",
    "CsvProcessor",
    "JsonProcessor",
    "RtfProcessor",
    "OdtProcessor",
    "EmlProcessor",
    "XlsxProcessor",
    "XlsProcessor",
    "XmlProcessor",
    "MsgProcessor",
    "OdsProcessor",
    "PptxProcessor",
    "PptProcessor",
    "YamlProcessor",
    "ImageProcessor",
    "ZipProcessor",
    "SqliteProcessor",
    "VcfProcessor",
    "MboxProcessor",
    "PropertiesProcessor",
    "IcalProcessor",
    "MarkdownProcessor",
]

# Auto-register all processors
# This allows new processors to be automatically discovered
# Simply import them above and they will be registered here
_registered_processors = [
    PdfProcessor(),
    DocxProcessor(),
    HtmlProcessor(),
    TextProcessor(),
    CsvProcessor(),
    JsonProcessor(),
    RtfProcessor(),
    OdtProcessor(),
    EmlProcessor(),
    XlsxProcessor(),
    XlsProcessor(),
    XmlProcessor(),
    MsgProcessor(),
    OdsProcessor(),
    PptxProcessor(),
    PptProcessor(),
    YamlProcessor(),
    ImageProcessor(),
    ZipProcessor(),
    SqliteProcessor(),
    VcfProcessor(),
    MboxProcessor(),
    PropertiesProcessor(),
    IcalProcessor(),
    MarkdownProcessor(),
]

# Register all processors with the registry
for processor in _registered_processors:
    FileProcessorRegistry.register(processor)
