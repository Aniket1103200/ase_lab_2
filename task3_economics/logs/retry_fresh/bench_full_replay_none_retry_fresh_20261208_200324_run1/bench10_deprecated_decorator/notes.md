Investigated the issue with transforms returning None instead of records. Made the following changes:
1. Updated the `apply` methods in several transform classes to ensure they return an empty list when no records are processed instead of returning None.
2. Modified the `flatten_record` function to return a non-empty dictionary instead of None to handle cases with missing fields effectively.
3. Retested the project, but some integration tests are still failing, indicating further issues exist that need addressing.