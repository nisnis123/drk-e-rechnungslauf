"""Declarative A4 layout, millimetres from the top left; no executable templates."""
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator, field_validator

PLACEHOLDERS = {
    'empfaenger': 'Empfängeranschrift', 'absenderzeile': 'Absenderzeile',
    'organisation': 'Name des Rechnungsstellers', 'anschrift': 'Anschrift des Rechnungsstellers',
    'kontakt': 'Kontakt des Rechnungsstellers', 'bankverbindung': 'Kontoverbindung',
    'steuerdaten': 'Steuerdaten', 'rechnungsnummer': 'Rechnungsnummer',
    'rechnungsdatum': 'Rechnungsdatum', 'faelligkeitsdatum': 'Fälligkeitsdatum',
    'seite': 'Aktuelle Seite', 'seiten': 'Gesamtseitenzahl',
}
TOKEN = re.compile(r'\{\{\s*([a-z]+)\s*\}\}')
FontFamily = Literal['sans', 'serif', 'mono', 'arial']

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

class Box(StrictModel):
    x: float = Field(ge=0, le=205)
    y: float = Field(ge=0, le=292)
    width: float = Field(ge=3, le=210)
    height: float = Field(ge=3, le=297)

    @model_validator(mode='after')
    def bounds(self):
        if self.x + self.width > 210.01 or self.y + self.height > 297.01:
            raise ValueError('Der Bereich liegt außerhalb der A4-Seite.')
        return self

class TextRun(StrictModel):
    text: str = Field(min_length=1, max_length=1800)
    bold: StrictBool = False
    italic: StrictBool = False
    underline: StrictBool = False
    font_family: FontFamily | None = None
    font_size: float | None = Field(default=None, ge=6, le=18, strict=True)


class TextField(Box):
    text: str = Field(min_length=1, max_length=1800)
    font_size: float = Field(default=8, ge=6, le=18)
    font_family: FontFamily = 'sans'
    runs: list[TextRun] | None = Field(default=None, min_length=1, max_length=256)
    align: Literal['left', 'center', 'right'] = 'left'
    line_spacing: float = Field(default=1.35, ge=1, le=2)

    @model_validator(mode='after')
    def formatting(self):
        if self.runs is not None and ''.join(run.text for run in self.runs) != self.text:
            raise ValueError('Formatierung und Text stimmen nicht überein. Bitte das Textfeld erneut bearbeiten.')
        return self

    @field_validator('text')
    @classmethod
    def tokens(cls, value):
        keys = TOKEN.findall(value)
        if any(key not in PLACEHOLDERS for key in keys) or any(c in TOKEN.sub('', value) for c in '{}'):
            raise ValueError('Unbekannter Platzhalter. Bitte einen Platzhalter aus der Liste wählen.')
        if any(ord(c) < 32 and c not in '\n\t' for c in value):
            raise ValueError('Der Text enthält unzulässige Steuerzeichen.')
        return value

def intersects(a, b):
    return min(a.x+a.width,b.x+b.width)-max(a.x,b.x) > .1 and min(a.y+a.height,b.y+b.height)-max(a.y,b.y) > .1

class PageLayout(StrictModel):
    body: Box
    fields: list[TextField] = Field(default_factory=list, max_length=12)
    clear: list[Box] = Field(default_factory=list, max_length=12)

    @model_validator(mode='after')
    def usable(self):
        if self.body.width < 120 or self.body.height < 120:
            raise ValueError('Der Rechnungsbereich muss mindestens 120 × 120 mm groß sein.')
        for i, field in enumerate(self.fields):
            if intersects(field,self.body) or any(intersects(field,other) for other in self.fields[:i]):
                raise ValueError('Textfelder dürfen weder den Rechnungsbereich noch ein anderes Textfeld überlagern.')
        return self

class Layout(StrictModel):
    body_font_family: FontFamily = 'sans'
    first: PageLayout
    following: PageLayout

class LetterheadPayload(StrictModel):
    layout: Layout
    first_image: str | None = Field(None, max_length=2800000)
    following_image: str | None = Field(None, max_length=2800000)


def default_layout():
    def box(x,y,w,h): return dict(x=x,y=y,width=w,height=h)
    def text(x,y,w,h,value,size=8): return dict(**box(x,y,w,h),text=value,font_size=size)
    page_number=text(172,280,28,7,'Seite {{seite}} / {{seiten}}',7)
    return Layout(first=PageLayout(body=Box(**box(22.5,96,123,173)),
        fields=[text(22.5,49,123,7,'{{absenderzeile}}',6.5),
                text(22.5,59,123,29,'{{empfaenger}}',10),
                text(153,49,44,174,'{{organisation}}\n\n{{anschrift}}\n\n{{kontakt}}\n\n{{bankverbindung}}\n\n{{steuerdaten}}',7.5),page_number],
        clear=[box(20,48,183,224),box(169,278,33,12)]),
        following=PageLayout(body=Box(**box(22.5,42,166,227)),fields=[page_number],
            clear=[box(20,35,183,237),box(169,278,33,12)]))
