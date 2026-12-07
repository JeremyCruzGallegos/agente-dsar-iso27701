from unittest.mock import patch

import pytest

from dsar_api.services import llm_service


def test_plain_ollama_response_extracts_citations(app):
    app.config['OLLAMA_MODEL'] = 'modelo-prueba'
    raw = {'model': 'modelo-prueba', 'message': {'content': 'Conclusión fundada [1] y [3].'}}
    with app.app_context(), patch.object(llm_service, '_request', return_value=raw) as request:
        result = llm_service.generate([{'role': 'user', 'content': 'caso'}])
    assert result['answer'] == 'Conclusión fundada [1] y [3].'
    assert result['citations'] == [1, 3]
    payload = request.call_args.args[1]
    assert 'format' not in payload
    assert payload['stream'] is False
    assert payload['options']['temperature'] == 0
    assert payload['options']['num_predict'] == 320
    assert payload['options']['num_ctx'] == 4096
    assert payload['keep_alive'] == '30m'


def test_compact_ollama_request_uses_smaller_context(app):
    app.config['OLLAMA_MODEL'] = 'modelo-prueba'
    app.config['LLM_MAX_OUTPUT_TOKENS'] = 60
    raw = {'model': 'modelo-prueba', 'message': {'content': 'Acceso aplicable [1].'}}
    with app.app_context(), patch.object(llm_service, '_request', return_value=raw) as request:
        llm_service.generate([{'role': 'user', 'content': 'caso'}])
    payload = request.call_args.args[1]
    assert payload['options']['num_predict'] == 60
    assert payload['options']['num_ctx'] == 2048


def test_empty_response_is_rejected(app):
    app.config['OLLAMA_MODEL'] = 'modelo-prueba'
    raw = {'message': {'content': '   '}}
    with app.app_context(), patch.object(llm_service, '_request', return_value=raw):
        with pytest.raises(llm_service.LLMInvalid):
            llm_service.generate([])


@pytest.mark.parametrize('response', ['{"pasajes":["9.1"]}', '{"pasajes":"1.1"}', '{}'])
def test_selection_rejects_invalid_passage_ids(app, response):
    app.config['OLLAMA_MODEL'] = 'modelo-prueba'
    with app.app_context(), patch.object(llm_service, '_request', return_value={'message': {'content': response}}):
        with pytest.raises(llm_service.LLMInvalid):
            llm_service.select_passages('¿Qué se registra?', {'1.1': 'Fecha y estado.'})
