"""Run with python -m tests.browser after installing Playwright and Chromium."""
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from agent.server import create_server, seed
from agent.store import Store


def check():
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as driver:
        store = Store(Path(directory) / 'ui.db')
        seed(store)
        with create_server(store, 0, True) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = driver.chromium.launch()
            try:
                page = browser.new_page(viewport={'width':1280, 'height':880})
                errors = []
                page.on('pageerror', lambda error: errors.append(error))
                page.goto(f'http://127.0.0.1:{server.server_port}')
                expect(page.locator('.ticket')).to_have_count(2)
                expect(page.locator('#chart circle')).to_have_count(40)
                page.screenshot(path='dashboard.png', full_page=True)
                page.get_by_role('button', name='Acknowledge').first.click()
                expect(page.get_by_text('acknowledged')).to_be_visible()
                page.get_by_role('button', name='Resolve').first.click()
                expect(page.locator('.ticket')).to_have_count(1)
                page.locator('input[type=checkbox]').check()
                expect(page.locator('.ticket')).to_have_count(2)
                page.set_viewport_size({'width':375, 'height':840})
                page.get_by_role('searchbox').fill('pump')
                expect(page.locator('#streams button')).to_have_count(4)
                page.locator('#streams button').last.click()
                expect(page.locator('select')).to_have_value('Pump-07 / temperature')
                assert page.evaluate('document.body.scrollWidth') <= 375
                assert not errors, errors
            finally:
                browser.close()
                server.shutdown()


if __name__ == '__main__':
    check()
