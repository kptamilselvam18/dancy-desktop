"""Write a data-only .xlsx with a frozen header and Excel filters."""
from io import BytesIO
from zipfile import ZipFile,ZIP_DEFLATED
from xml.sax.saxutils import escape
from django.http import HttpResponse
import math,re

def col(n):
    name=''
    while n:
        n,i=divmod(n-1,26)
        name=chr(65+i)+name
    return name

def workbook(sheets):
    stream=BytesIO()
    main='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    pkg='http://schemas.openxmlformats.org/package/2006/relationships'
    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.'
    types='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+f'<Override PartName="/xl/workbook.xml" ContentType="{mime}sheet.main+xml"/>'
    book=f'<workbook xmlns="{main}" xmlns:r="{office}"><sheets>'
    rels=f'<Relationships xmlns="{pkg}">'
    with ZipFile(stream,'w',ZIP_DEFLATED) as z:
        z.writestr('_rels/.rels',rels+f'<Relationship Id="rId1" Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        for i,(title,rows) in enumerate(sheets.items(),1):
            part=f'worksheets/sheet{i}.xml'
            types+=f'<Override PartName="/xl/{part}" ContentType="{mime}worksheet+xml"/>'
            book+=f'<sheet name="{escape(title)}" sheetId="{i}" r:id="rId{i}"/>'
            rels+=f'<Relationship Id="rId{i}" Type="{office}/worksheet" Target="{part}"/>'
            xml=[f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="{len(rows[0])}" width="23" customWidth="1"/></cols><sheetData>']
            for n,row in enumerate(rows,1):
                xml.append(f'<row r="{n}">')
                for j,v in enumerate(row,1):
                    if v is None: continue
                    pos=col(j)+str(n)
                    if isinstance(v,(int,float)) and math.isfinite(v):
                        xml.append(f'<c r="{pos}"><v>{v}</v></c>')
                    else:
                        txt=escape(re.sub(r'[\x00-\x08\x0b-\x1f]','',str(v))[:32767])
                        xml.append(f'<c r="{pos}" t="inlineStr"><is><t>{txt}</t></is></c>')
                xml.append('</row>')
            xml.append(f'</sheetData><autoFilter ref="A1:{col(len(rows[0]))}{len(rows)}"/></worksheet>')
            z.writestr('xl/'+part,''.join(xml))
        z.writestr('[Content_Types].xml',types+'</Types>')
        z.writestr('xl/workbook.xml',book+'</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',rels+'</Relationships>')
    response=HttpResponse(stream.getvalue(),content_type=mime+'sheet')
    response['Content-Disposition']='attachment; filename="DancY.xlsx"'
    return response
