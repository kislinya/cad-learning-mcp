import os,sys,tempfile,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
TMP=tempfile.TemporaryDirectory()
os.environ["CAD_LEARNING_HOME"]=str(Path(TMP.name)/"data")
os.environ["CAD_LEARNING_MATERIALS"]=str(Path(TMP.name)/"files")
import materials as m
class Tests(unittest.TestCase):
    def setUp(self):
        for p in list(m.folder().glob("*")) if m.folder().exists() else []:
            if p.is_file():p.unlink()
        m.folder().mkdir(exist_ok=True)
        for p in m.APP.glob("materials.sqlite3*"):p.unlink()
    def test_change_delete_dedupe(self):
        f=m.folder()/"shaft.txt"; f.write_text("Диаметр вала десять",encoding="utf-8")
        (m.folder()/"copy.md").write_bytes(f.read_bytes())
        self.assertEqual(m.scan()["counts"]["indexed"],2)
        self.assertEqual(len(m.search("диаметр")["results"]),1)
        f.write_text("Ширина шпонки",encoding="utf-8")
        self.assertEqual(m.search("шпонки")["results"][0]["path"],"shaft.txt")
        f.unlink()
        self.assertFalse(m.search("шпонки")["results"])
    def test_docx_xlsx(self):
        with zipfile.ZipFile(m.folder()/"doc.docx","w") as z:
            z.writestr("word/document.xml",'<w:document xmlns:w="urn:test"><w:p><w:r><w:t>Допуск отверстия</w:t></w:r></w:p></w:document>')
        with zipfile.ZipFile(m.folder()/"sheet.xlsx","w") as z:
            z.writestr("xl/worksheets/sheet1.xml",'<worksheet><sheetData><row><c r="A1" t="inlineStr"><is><t>Посадка</t></is></c><c r="B1"><v>25</v></c></row></sheetData></worksheet>')
        self.assertEqual(m.search("отверстия")["results"][0]["path"],"doc.docx")
        self.assertIn("A1=Посадка",m.search("посадка")["results"][0]["excerpt"])
    def test_pdf_no_text(self):
        from pypdf import PdfWriter
        w=PdfWriter();w.add_blank_page(width=100,height=100)
        with (m.folder()/"empty.pdf").open("wb") as fh:w.write(fh)
        self.assertEqual(m.scan()["counts"]["no_text"],1)
    def test_missing_folder(self):
        os.environ["CAD_LEARNING_MATERIALS"]=str(Path(TMP.name)/"missing")
        try:self.assertFalse(m.scan()["ok"])
        finally:os.environ["CAD_LEARNING_MATERIALS"]=str(Path(TMP.name)/"files")
if __name__=="__main__":unittest.main(verbosity=2)
