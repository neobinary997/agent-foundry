-- Run under the application role and its configured search path, even with Flyway disabled.
SELECT vector_dims('[1,0]'::vector), '[1,0]'::vector <=> '[0,1]'::vector;
