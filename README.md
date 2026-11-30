# Django DMICP Template Toolkit

A proof-of-concept Django application for exploring legacy DMICP / EMIS PCS clinical templates, mapping Read codes to SNOMED CT and investigating migration to modern clinical template formats.

The application uses PostgreSQL for persistence and supports local development in a VS Code Dev Container and deployment to OpenShift.

## Features

- Import EMIS PCS `.tex` template files and preview their layout in a browser.
- Inspect template controls, data-entry fields and associated clinical codes.
- Explore Read-to-SNOMED CT mappings, including data-entry, diary and last-entry codes.
- Export clinical code information for review and analysis.
- Export a generic representation of template controls and convert these into Mercury-compatible structures.
- Explore clinical calculation and interface prototypes, including audiometry.

Note, for the Mercury export, individual controls are converted into reasonable equivalents, but logical grouping into Mercury steps and full behavioural equivalence are not yet established.

## Technology stack

| Component | Technology |
| --- | --- |
| Backend | Python 3.12 / Django 5.2 |
| Database | PostgreSQL (15 in the OpenShift deployment) |
| Frontend | Django templates, HTML, CSS and JavaScript |
| Local development | VS Code Dev Containers |
| Deployment | OpenShift, BuildConfigs and ImageStreams |

## Local development

Clone the repository and open it in VS Code:

```bash
git clone https://github.com/MikeForde/Django_PostgreSQL.git
cd Django_PostgreSQL
code .
```

Use **Dev Containers: Reopen in Container** from the VS Code command palette. The container provides the Python development environment. From the directory containing `manage.py`, install the project dependencies:

```bash
python -m pip install -r requirements.txt
python -m django --version
```

Check that the Dev Container's `postCreateCommand` does not override the Django version specified in `requirements.txt`.

### Database configuration

Configure the local `.env` file to point to an accessible PostgreSQL database. The development container is configured to use `DOTENV_PATH=/workspace/.env`; ensure the file exists at the configured location.

For a database running on the host machine, `host.docker.internal` may be used where supported by Docker - though this will work on Linux, where you need to specify the ip address (which is liable to change but easily obtained via the Docker UI). For a remote OpenShift database, use an authorised port-forward as described below.

### Start the application

For a local development database, apply any outstanding migrations and start Django:

```bash
python manage.py check
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

Open <http://localhost:8000/>. Port 8000 is forwarded by the Dev Container configuration.

To create a local administrator account:

```bash
python manage.py createsuperuser
```

The Django administration interface is normally available at `/admin/`.

## Working with clinical templates

### Importing EMIS templates

Visit `/import-tex/` to upload an EMIS PCS `.tex` file and preview its layout. These are legacy clinical template files, not LaTeX documents.

The rendered template provides a starting point for inspecting the original controls and clinical code associations.

### Clinical terminology

The project supports investigation of legacy Read codes and their SNOMED CT equivalents. Review mappings before reuse, particularly where a code is ambiguous, unmapped or associated with a last-entry or diary operation rather than direct data entry.

### Mercury export

The conversion workflow separates extraction of the original template controls from generation of the target format:

```text
EMIS PCS .tex file
        |
        v
Rendered DMICP template
        |
        v
Generic control snapshot
        |
        v
Other template exports (e.g., Formio, openText, openEHR, Mercury)
```

The generic snapshot provides an intermediate representation of the controls, allowing target-specific conversion to evolve independently of the original DMICP rendering.

## OpenShift deployment

The application has been deployed using OpenShift BuildConfigs, ImageStreams and Deployments. The deployment environment uses FIPS restrictions and a PostgreSQL service.

### Django settings

Configure the deployed application with the appropriate database connection and public route settings:

- `ALLOWED_HOSTS`: include the public OpenShift route hostname (without the URL scheme).
- `CSRF_TRUSTED_ORIGINS`: include the full trusted origin, including `https://`, to support authenticated forms and the administration interface.
- Configure the Django secret key securely and disable debug mode in deployed environments.

Use the settings module's expected environment variable syntax rather than assuming a particular delimiter or configuration format.

### Build and rollout

After committing and pushing changes, trigger the configured OpenShift build if it does not start automatically. Verify that the build succeeds, the deployment uses the new image and the rollout completes.

Example commands:

```bash
NS=name-of-your-os-namespace
oc -n "$NS" get bc,is,deploy
oc -n "$NS" get pods
oc -n "$NS" rollout status deployment/django-postgre-sql
oc -n "$NS" get deployment django-postgre-sql \
  -o jsonpath='{.spec.template.spec.containers[*].image}'
```

If the deployment does not automatically roll out, check its ImageStream trigger and image reference. A rollout restart can recreate pods, but does not itself guarantee that a newly built image will be used.

```bash
oc -n "$NS" rollout restart deployment/django-postgre-sql
oc -n "$NS" rollout status deployment/django-postgre-sql
oc -n "$NS" logs deployment/django-postgre-sql --tail=100
```

### Connecting to the OpenShift database

Where direct database access is restricted, use `oc port-forward` from an authenticated terminal on the development machine:

```bash
NS=name-of-your-os-namespace
oc -n "$NS" get svc
oc -n "$NS" port-forward svc/postgresql15 15432:5432
```

Keep the forwarding terminal open. Configure the local Django environment to use the forwarded database port and the correct database name and credentials. A Dev Container must be able to reach the forwarding listener; a loopback-only listener on the host may not be reachable from inside the container. Use an approved networking arrangement rather than exposing the database port publicly.

Once connected, Django management commands can be run from the local Dev Container, including:

```bash
python manage.py showmigrations
python manage.py createsuperuser
```

For schema changes, first confirm the target database, review the migration plan and take an appropriate backup before running `python manage.py migrate`. Do not run migrations against a shared or deployed database merely as part of routine local startup.

### FIPS compatibility and security

The organisational OpenShift environment operates under FIPS restrictions. Historically, MD5-related compatibility issues were addressed using a monkey patch in `manage.py`. Review that implementation against the current Django version and ensure any required compatibility handling also applies to the actual deployed application entry point. Do not assume that replacing MD5 with SHA-256 globally is safe or compatible with every protocol.

The November 2026 remediation included upgrading Django from 5.2.11 to 5.2.13 and refreshing the Python 3.12 base image with patched system libraries. Maintain supported dependencies and verify the deployed image against current vulnerability scan results.

## Project status

This is an experimental toolkit, not a production clinical system. Imported templates, terminology mappings, clinical calculations and generated templates require independent validation before operational use. Use synthetic or appropriately authorised data during development.
