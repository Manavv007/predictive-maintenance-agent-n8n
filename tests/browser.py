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
                from agent.service import dispatch
                dispatch(store, '/v1/sensors', True, dict(machine_id='Test',sensor='probe',unit='V',
                                                         detector=dict(method='adaptive')))
                for _ in range(100):
                    dispatch(store, '/v1/ingest', True, dict(machine_id='Test',load_pct=90,
                             readings=[dict(sensor='probe',unit='V',value=12)]))
                page.reload()
                expect(page.locator('#baseline-list')).to_contain_text('Test / probe / high')
                page.on('dialog', lambda dialog: dialog.accept('Checked') if dialog.type == 'prompt'
                        else dialog.accept())
                page.get_by_role('button', name='Verify', exact=True).click()
                expect(page.locator('#baseline-list')).to_contain_text('Verified reference')
                page.get_by_role('button', name='Reset', exact=True).click()
                expect(page.locator('#baseline-list')).to_contain_text('Learning 0/100')
                expect(page.locator('#baseline-history')).to_contain_text('Checked')
                dispatch(store,'/v1/sensors',True,dict(machine_id='Test',sensor='aux',unit='V'))
                dispatch(store,'/v1/groups',True,dict(machine_id='Test',sensors=['probe','aux']))
                dispatch(store,'/v1/ingest',True,dict(machine_id='Test',
                         readings=[dict(sensor='probe',unit='V',value=12)]))
                page.reload()
                expect(page.locator('#group-list')).to_contain_text('Unavailable · aux')
                assert not errors, errors
            finally:
                browser.close()
                server.shutdown()


if __name__ == '__main__':
    check()
