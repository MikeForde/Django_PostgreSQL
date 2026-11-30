# TT-MICP — Transitional Tool for Medical Information Capture Processes

A proof-of-concept Django application for examining how legacy DMICP / EMIS PCS clinical information is captured and stored, and for trying out possible approaches to future medical information capture. It brings together database record examples, legacy templates and documents, clinical terminology, and interactive clinical interface prototypes.

The application uses PostgreSQL for persistence and supports local development in a VS Code Dev Container and deployment to OpenShift.

## Explore the application

| Area | What you can do | Start at |
| --- | --- | --- |
| Clinical record examples | Browse events and consultations, inspect individual records and view a consultation alongside its related events. These views use existing EMIS patient tables. | `/events/`, `/consultations/` |
| EMIS PCS templates | Choose a library `.tex` file or upload one, render its controls, inspect associated Read codes and explore experimental exports. | `/import-tex/` |
| DOCX documents | Browse a document library by list, search or folder tree; preview a document and inspect extracted legacy form-field codes and prompts. | `/import-docx/` |
| Read → SNOMED CT | Look up mappings alongside template codes; search and maintain separate international (INT) and UK mapping tables. | `/read-snomed/int/`, `/read-snomed/uk/` |
| Dental chart | Try an interactive chart for observations and existing, planned or replacement restorations; review selections and copy their JSON. | `/dental/` |
| Audiometry | Enter current and previous hearing thresholds, compare audiograms and explore automated analysis such as H grades, warning/referral levels and change over time. | `/audio/` |
| Advanced grading concepts | Explore interactive Army, Naval and RAF medical grading and limitation interfaces, including PULHHEEMS and service-specific guidance. | `/army/grading/`, `/naval/grading/`, `/raf/grading/` |

These are exploratory interfaces and calculations, not clinical decision or record-entry services.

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

The Django administration interface is normally available at `/admin/`. The event and consultation examples require access to the existing `emispatient` tables (`mr_event`, `mr_consultation` and, for the combined view, `mr_consultation_content`); their Django models are unmanaged, so `migrate` does not create them. Other pages can be explored without those example records.

## Clinical records and prototype interfaces

### Events and consultations

Use `/events/` and `/consultations/` to browse up to 100 records in each list, then open a record for its fields. From a consultation, the combined view displays related events in consultation order. This is a way to inspect the shape and presentation of existing clinical data, not an editor for those records.

### DOCX document library

At `/import-docx/`, select a document from `docx_library/` using the list, search or tree view. The fast preview shows a simplified rendering; **Full preview** renders the document in the browser. The adjacent panel extracts labelled legacy text form fields from the DOCX XML, including Read/diary code and free-text prompt information where available. Extraction is best-effort and does not cover every Word field type. The last selection and preview mode are remembered in the session.

### Dental and audiometry prototypes

At `/dental/`, interact with the dental chart and switch between observations and restoration categories. The selections panel offers **Clear all** and **Copy JSON** for inspecting the resulting data.

At `/audio/`, enter thresholds for current and previous audiograms to see charts and exploratory automated assessments. The separate audiogram comparison view is also used from compatible rendered templates; it compares dates, values and changes in hearing measurements.

### Army, Naval and RAF grading

Visit `/army/grading/`, `/naval/grading/` or `/raf/grading/` to try the service-specific advanced grading concepts. They demonstrate interactive grading, PULHHEEMS profiles, limitations and contextual guidance. These browser prototypes do not persist submitted grading decisions.

## Working with clinical templates

### Importing EMIS templates

Visit `/import-tex/` to select an example from `tex_library/` or upload an EMIS PCS `.tex` file and preview its layout. These are legacy clinical template files, not LaTeX documents. Library files can be selected by list, search or target-path tree; the latest rendered template is restored from a session snapshot.

The rendered template provides a starting point for inspecting controls, data-entry and diary Read codes, and template-specific interactions. The Read-code panel supports code exports for review.

### Clinical terminology

The template view can look up legacy Read codes against local SNOMED CT mapping tables (INT first, then UK) and presents mapping information alongside the codes. To populate the tables from the included TSVs after migrating the database, run:

```bash
python manage.py import_read_snomed_maps
```

The separate `/read-snomed/int/` and `/read-snomed/uk/` pages let you search and manage mapping rows. Set `READ_SNOMED_ADMIN_PASSWORD` in the application environment to enable this session-gated interface; without it, the mapping-management pages are unavailable. Review mappings before reuse, particularly where a code is ambiguous, unmapped or associated with a last-entry or diary operation rather than direct data entry.

### Experimental template exports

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
Target-specific exports (Formio, OpenText, openEHR, Mercury)
```

The generic snapshot provides an intermediate representation of the controls, allowing target-specific conversion to evolve independently of the original DMICP rendering. The template page includes experimental export controls for these formats; Mercury JSON can be checked against the bundled schema through `/api/mercury/validate/`. These are prototypes: individual Mercury controls have reasonable equivalents, but grouping into steps and full behavioural equivalence are not established.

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
