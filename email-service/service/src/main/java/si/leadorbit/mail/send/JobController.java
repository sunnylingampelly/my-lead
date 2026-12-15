package si.leadorbit.mail.send;

import java.util.List;
import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/v1/tenants/{organizationId}")
public class JobController {

    private final JobService service;

    public JobController(JobService service) {
        this.service = service;
    }

    @PostMapping("/recipient-uploads")
    public JobService.UploadUrl upload(@PathVariable String organizationId) {
        return service.uploadUrl(organizationId);
    }

    @PostMapping("/jobs")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public JobRecord create(@PathVariable String organizationId, @RequestBody JobService.CreateJob req) {
        return service.create(organizationId, req);
    }

    @GetMapping("/jobs")
    public List<JobRecord> list(@PathVariable String organizationId) {
        return service.list(organizationId);
    }

    @GetMapping("/jobs/{id}")
    public Map<String, Object> progress(@PathVariable String organizationId, @PathVariable String id) {
        return service.progress(organizationId, id);
    }

    @PostMapping("/jobs/{id}/pause")
    public JobRecord pause(@PathVariable String organizationId, @PathVariable String id) {
        return service.pause(organizationId, id);
    }

    @PostMapping("/jobs/{id}/resume")
    public JobRecord resume(@PathVariable String organizationId, @PathVariable String id) {
        return service.resume(organizationId, id);
    }

    @PostMapping("/jobs/{id}/cancel")
    public Map<String, Object> cancel(@PathVariable String organizationId, @PathVariable String id) {
        return service.cancel(organizationId, id);
    }
}
