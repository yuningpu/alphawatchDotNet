using AlphaWatch.Models;
using AlphaWatch.Services;
using Microsoft.AspNetCore.Mvc;
using System.Diagnostics;

namespace AlphaWatch.Controllers
{
    public class HomeController (IAiService aiService) : Controller
    {
        public async Task<IActionResult> Index(CancellationToken ct)
        {
            ViewBag.Answer = await aiService.AskAsync("Who is the current president of the US?", ct);
            return View();
        }

        public IActionResult Privacy()
        {
            return View();
        }

        [ResponseCache(Duration = 0, Location = ResponseCacheLocation.None, NoStore = true)]
        public IActionResult Error()
        {
            return View(new ErrorViewModel { RequestId = Activity.Current?.Id ?? HttpContext.TraceIdentifier });
        }
    }
}
