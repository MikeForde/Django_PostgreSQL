// texMercuryValidation.js
(function () {
    'use strict';

    const endpoint =
        document.currentScript?.dataset.validationUrl ||
        '/api/mercury/validate/';

    function getCsrfToken() {
        const input = document.querySelector(
            '[name="csrfmiddlewaretoken"]'
        );

        if (input?.value) {
            return input.value;
        }

        const cookie = document.cookie
            .split(';')
            .map(c => c.trim())
            .find(c => c.startsWith('csrftoken='));

        return cookie
            ? decodeURIComponent(cookie.substring(
                'csrftoken='.length
              ))
            : '';
    }

    async function validateMercuryTemplate(template) {
        try {
            const response = await fetch(endpoint, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCsrfToken()
                },
                body: JSON.stringify(template)
            });

            if (!response.ok) {
                throw new Error(
                    `Validation HTTP error: ${response.status}`
                );
            }

            return await response.json();

        } catch (error) {
            console.error(
                '[Mercury] Validation failed:',
                error
            );

            return {
                valid: false,
                errors: [{
                    path: '/',
                    message: error.message
                }]
            };
        }
    }

    window.validateMercuryTemplate =
        validateMercuryTemplate;

})();