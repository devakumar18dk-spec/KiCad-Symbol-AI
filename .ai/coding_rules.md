# Coding Rules

## General

* Use Python type hints everywhere.
* Use TypeScript strict mode.
* No placeholder functions.
* No TODO comments.
* No duplicated code.
* Keep files under ~400 lines.
* Prefer composition over inheritance.

## Backend

* Business logic must not live in route files.
* Use Pydantic models for request/response schemas.
* Return structured API responses.
* Write unit tests for services.

## Frontend

* Use functional React components.
* Keep components small and reusable.
* Separate UI from data fetching logic.
* Use TanStack Query for server state.

## Error Handling

Every API response must follow:

{
"status": "success | error",
"message": "human readable",
"data": {}
}

## Naming

* snake_case for Python files
* PascalCase for React components
* camelCase for variables and functions
* UPPER_CASE for constants

## Git

Commit after every completed milestone.
