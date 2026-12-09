"""PDF files built in memory for upload tests."""

import fitz


def text_pdf() -> bytes:
	with fitz.open() as doc:
		doc.new_page().insert_text((72, 72), 'Attention is all you need')
		return doc.tobytes()


def image_only_pdf() -> bytes:
	"""A scanned-style PDF: one page holding only an image, no text layer."""
	pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64), False)
	pixmap.clear_with(200)
	with fitz.open() as doc:
		page = doc.new_page()
		page.insert_image(page.rect, stream=pixmap.tobytes('png'))
		return doc.tobytes()


def password_protected_pdf() -> bytes:
	with fitz.open() as doc:
		doc.new_page().insert_text((72, 72), 'secret')
		return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='user')


def owner_password_only_pdf() -> bytes:
	"""Encrypted with permissions only: anyone can still open and read it."""
	with fitz.open() as doc:
		doc.new_page().insert_text((72, 72), 'readable')
		return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='')


def corrupted_pdf() -> bytes:
	return b'%PDF-1.7\n' + b'\x00garbage that is not a PDF body\n' * 64


def fake_pdf() -> bytes:
	return b'This is a text file renamed to .pdf\n'
