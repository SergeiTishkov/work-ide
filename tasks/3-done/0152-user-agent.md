# 0152 Improve the User-Agent to increase the number of vacancies returned

Source: the owner, 2026-12-07
Scope: tools, docs

## Business
The person needs job boards to return vacancies reliably. Improve the request
identity so more available vacancies appear in the results.

## Implementation
Use a Chrome on iPad User-Agent and remove obsolete bot-specific contact
configuration and documentation.

## Items
- DONE - Return a Chrome on iPad User-Agent from the common builder.
- DONE - Remove bot-specific User-Agent contact instructions from docs and
  identity templates.
- DONE - Update the identity test to check for the iPad Chrome signature.
