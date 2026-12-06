"""Reglas ZA/ZB del anexo: tamaño, codificación, caracteres de edición, prefijos y esquema."""
from sandbox.official import transport


def codes(xml):
    return [f.code for f in transport.check_package(xml)]


def test_declaration_newline_is_normal_but_formatting_between_tags_is_not():
    assert codes(b"<?xml version='1.0' encoding='UTF-8'?>\n<a><b>x</b></a>") == []
    assert codes(b"<?xml version='1.0' encoding='UTF-8'?>\n<a>\n  <b>x</b>\n</a>") == ["ZB02"]
    assert codes(b"<a><b>x</b></a>\n") == ["ZB02"]                  # nada después de la última etiqueta
    assert codes(b" <a/>") == ["ZB02"]
    assert codes(b"<a><b>una\nnota</b></a>") == []                   # el salto DENTRO de un texto no es de edición


def test_size_and_encoding():
    assert codes(b"<?xml version='1.0' encoding='ISO-8859-1'?><a/>") == ["ZB03"]
    assert codes(b"<?xml version='1.0' encoding='utf-8'?><a/>") == []
    assert codes(b"<a>" + b"x" * (500 * 1024) + b"</a>") == ["ZA01"]
